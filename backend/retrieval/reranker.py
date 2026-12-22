"""Local CPU cross-encoder reranking for Ideoscribe candidates.

The model is loaded lazily once per process. Passage and table candidates are
copied before ranking so the original retrieval results are not mutated.
"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Any

import numpy as np


MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L6-v2"
MODEL_FILE = "onnx/model_O3.onnx"
# Fixed version, so scores (and the thresholds in gating.py) never shift.
MODEL_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
MODEL_MAX_LENGTH = 512
DEFAULT_RERANK_CANDIDATES = 50

_MAX_PASSAGE_BODY_CHARS = 1400
_MAX_TABLE_BODY_CHARS = 1200
_MAX_ABSTRACT_CHARS = 1200
_MAX_FIGURE_BODY_CHARS = 1200

_model = None
_model_lock = Lock()


class CrossEncoderModel:
    """The cross-encoder in ONNX format, run by onnxruntime.

    Gives the same scores as the PyTorch model (differences up to 0.01) in
    less than half the time. Texts are scored one by one on several cores,
    which is faster on a CPU than larger batches.
    """

    def __init__(self):
        import onnxruntime
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        model_file, tokenizer_file = (
            hf_hub_download(MODEL_NAME, filename, revision=MODEL_REVISION)
            for filename in (MODEL_FILE, "tokenizer.json")
        )

        self._tokenizer = Tokenizer.from_file(tokenizer_file)
        self._tokenizer.enable_truncation(MODEL_MAX_LENGTH)
        self._tokenizer.no_padding()

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            model_file, options, providers=["CPUExecutionProvider"]
        )
        self._input_names = {item.name for item in self._session.get_inputs()}

        # Shared by all searches, so many visitors never start more threads
        # than there are cores.
        self._pool = ThreadPoolExecutor(
            max_workers=os.cpu_count() or 1,
            thread_name_prefix="reranker",
        )

    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        """One relevance score per (query, text) pair, in the same order."""
        return list(self._pool.map(self._score, self._tokenizer.encode_batch(pairs)))

    def _score(self, encoding) -> float:
        inputs = {
            "input_ids": encoding.ids,
            "attention_mask": encoding.attention_mask,
            "token_type_ids": encoding.type_ids,
        }
        logits = self._session.run(None, {
            name: np.array([values], dtype=np.int64)
            for name, values in inputs.items()
            if name in self._input_names
        })[0]
        return float(logits[0][0])


def _get_model():
    """Load the cross-encoder once, only when the first search needs it."""
    global _model

    if _model is not None:
        return _model

    with _model_lock:
        if _model is None:
            try:
                _model = CrossEncoderModel()
            except Exception as exc:
                raise RuntimeError(
                    f"Could not load reranker '{MODEL_NAME}'. "
                    "Check the Hugging Face model download/network access and "
                    "available memory, then retry."
                ) from exc

    return _model


def warm_up():
    """Load the cross-encoder once (best effort) so the first search is warm.

    Returns True when the model is loaded. Failures are reported to the
    caller instead of raised so application startup is never blocked or
    crashed by a model-download problem; the first real search will
    surface the same error through the normal reranking path.
    """
    try:
        _get_model()
        return True
    except Exception as exc:  # noqa: BLE001 - warm-up must be best effort
        print(f"[RERANKER WARM-UP FAILED] {exc}")
        return False


def _clean_text(value: Any) -> str:
    """Return a normalized single-line string for cross-encoder scoring."""
    if isinstance(value, (list, tuple)):
        parts = [_clean_text(item) for item in value]
        return " | ".join(part for part in parts if part)

    if not isinstance(value, str):
        return ""

    # Rejoin hyphenated line wraps from PDF extraction only inside the
    # ephemeral reranker string; original PDF records remain untouched.
    cleaned = re.sub(
        r"([A-Za-z])-\s*\r?\n\s*([A-Za-z])",
        r"\1\2",
        value,
    )

    return re.sub(r"\s+", " ", cleaned).strip()


def _truncate_text(text: str, max_chars: int) -> str:
    """Truncate text at a word boundary to fit within the 512-token window."""
    if len(text) <= max_chars:
        return text

    truncated = text[:max_chars]
    last_space = truncated.rfind(" ")

    if last_space > int(max_chars * 0.7):
        return truncated[:last_space].rstrip()

    return truncated.rstrip()


def _clean_table_body(table_text: str) -> str:
    """Strip redundant metadata prefixes and [empty] cell clutter from table_text."""
    if not isinstance(table_text, str) or not table_text.strip():
        return ""

    kept_lines = []

    for raw_line in table_text.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        if re.match(
            r"^(?:Table title|Section|Parent section|Extraction method|Table data)\s*:",
            line,
            flags=re.IGNORECASE,
        ):
            continue

        if re.match(
            r"^Column headers\s*:",
            line,
            flags=re.IGNORECASE,
        ):
            continue

        cells = [
            cell.strip()
            for cell in line.split("|")
            if cell.strip() and cell.strip() != "[empty]"
        ]

        if cells:
            kept_lines.append(" | ".join(cells))

    cleaned = " ; ".join(kept_lines)

    return _clean_text(cleaned)


def _build_passage_text(candidate: dict[str, Any]) -> str:
    """Build a compact context string for a passage candidate."""
    content = _truncate_text(
        _clean_text(candidate.get("content")),
        _MAX_PASSAGE_BODY_CHARS,
    )

    title = _truncate_text(
        _clean_text(candidate.get("title")),
        240,
    )

    section = _truncate_text(
        _clean_text(candidate.get("section_title")),
        140,
    )

    parent_section = _truncate_text(
        _clean_text(candidate.get("parent_section_title")),
        140,
    )

    context_parts = []

    if title:
        context_parts.append(f"Paper title: {title}")

    if parent_section:
        context_parts.append(f"Parent section: {parent_section}")

    if section and section != parent_section:
        context_parts.append(f"Section: {section}")

    if content:
        context_parts.append(f"Passage: {content}")

    return "\n".join(context_parts)


def _build_table_text(candidate: dict[str, Any]) -> str:
    """Build a table-aware context string for cross-encoder evaluation."""
    title = _truncate_text(
        _clean_text(candidate.get("title")),
        240,
    )

    table_title = _truncate_text(
        _clean_text(candidate.get("table_title")),
        240,
    )

    section = _truncate_text(
        _clean_text(candidate.get("section_title")),
        140,
    )

    parent_section = _truncate_text(
        _clean_text(candidate.get("parent_section_title")),
        140,
    )

    column_headers = _truncate_text(
        _clean_text(candidate.get("column_headers")),
        240,
    )

    table_body = _truncate_text(
        _clean_table_body(candidate.get("table_text") or ""),
        _MAX_TABLE_BODY_CHARS,
    )

    if not table_body:
        table_body = _truncate_text(
            _clean_text(candidate.get("table_text")),
            _MAX_TABLE_BODY_CHARS,
        )

    footnotes = _truncate_text(
        _clean_text(candidate.get("footnotes")),
        240,
    )

    context_parts = []

    if title:
        context_parts.append(f"Paper title: {title}")

    if parent_section:
        context_parts.append(f"Parent section: {parent_section}")

    if section and section != parent_section:
        context_parts.append(f"Section: {section}")

    if table_title:
        context_parts.append(f"Table title: {table_title}")

    if column_headers:
        context_parts.append(f"Columns: {column_headers}")

    if table_body:
        context_parts.append(f"Table data: {table_body}")

    if footnotes:
        context_parts.append(f"Table footnotes: {footnotes}")

    return "\n".join(context_parts)


def _build_figure_text(candidate: dict[str, Any]) -> str:
    """Caption, citing sentences and description for figure reranking."""
    title = _truncate_text(_clean_text(candidate.get("title")), 240)
    caption = _clean_text(candidate.get("caption"))
    references = candidate.get("referenced_by") or []
    if isinstance(references, str):
        references = references.splitlines()
    references_text = _clean_text(" ".join(str(item) for item in references))
    description = _clean_text(candidate.get("description"))

    if not (caption or references_text or description):
        return ""

    number = candidate.get("figure_number")
    figure_type = str(candidate.get("figure_type") or "figure").replace("_", " ")
    label = f"Figure {number}" if number else "Figure"

    context_parts = []
    if title:
        context_parts.append(f"Paper title: {title}")
    context_parts.append(f"{label} ({figure_type})")
    body_parts = []
    if caption:
        body_parts.append(f"Caption: {caption}")
    if description:
        body_parts.append(f"Description: {description}")
    if references_text:
        body_parts.append(f"Referenced in text: {references_text}")
    context_parts.append(
        _truncate_text("\n".join(body_parts), _MAX_FIGURE_BODY_CHARS)
    )
    return "\n".join(context_parts)


def _build_document_text(candidate: dict[str, Any]) -> str:
    """Build a paper-level title + abstract/summary string for document reranking."""
    title = _truncate_text(
        _clean_text(candidate.get("title")),
        260,
    )

    abstract = _truncate_text(
        _clean_text(
            candidate.get("abstract") or candidate.get("summary_fallback")
        ),
        _MAX_ABSTRACT_CHARS,
    )

    context_parts = []

    if title:
        context_parts.append(f"Paper title: {title}")

    if abstract:
        context_parts.append(f"Abstract: {abstract}")

    return "\n".join(context_parts)


def _score_candidates(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int,
    text_builder,
    score_field: str,
    rank_field: str,
    ranking_stage: str,
) -> list[dict[str, Any]]:
    """Score the first top_k usable candidates and return them by score."""

    # ---------------------------------------------------------
    # Step 1: Validate input.
    # ---------------------------------------------------------

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Reranking query cannot be empty.")

    if (
        not isinstance(top_k, int)
        or isinstance(top_k, bool)
        or top_k <= 0
    ):
        raise ValueError(
            "Reranking candidate limit must be a positive integer."
        )

    if not candidates:
        return []

    # ---------------------------------------------------------
    # Step 2: Validate and prepare candidates.
    #
    # IMPORTANT:
    # Do not apply top_k before validating candidates.
    # Invalid candidates must not consume the scoring limit.
    # ---------------------------------------------------------

    usable_candidates = []
    pairs = []

    for candidate in candidates:

        if not isinstance(candidate, dict):
            continue

        candidate_text = text_builder(candidate)

        if not isinstance(candidate_text, str) or not candidate_text.strip():
            continue

        usable_candidates.append(dict(candidate))

        pairs.append(
            (query.strip(), candidate_text)
        )

    # ---------------------------------------------------------
    # Step 3: Apply the candidate limit after validation.
    # ---------------------------------------------------------

    usable_candidates = usable_candidates[:top_k]
    pairs = pairs[:top_k]

    if not pairs:
        return []

    # ---------------------------------------------------------
    # Step 4: Load the model and calculate scores.
    # ---------------------------------------------------------

    model = _get_model()

    try:
        scores = model.predict(pairs)

    except Exception as exc:
        raise RuntimeError(
            f"Cross-encoder {ranking_stage} scoring failed."
        ) from exc

    # ---------------------------------------------------------
    # Step 5: Validate model output.
    # ---------------------------------------------------------

    if len(scores) != len(usable_candidates):
        raise RuntimeError(
            f"Cross-encoder returned {len(scores)} scores for "
            f"{len(usable_candidates)} candidates."
        )

    # ---------------------------------------------------------
    # Step 6: Attach scores to candidate copies.
    # ---------------------------------------------------------

    ranked = []

    for candidate, score in zip(usable_candidates, scores):
        candidate[score_field] = float(score)
        ranked.append(candidate)

    # ---------------------------------------------------------
    # Step 7: Sort candidates by cross-encoder score.
    # ---------------------------------------------------------

    ranked.sort(
        key=lambda item: item[score_field],
        reverse=True,
    )

    # ---------------------------------------------------------
    # Step 8: Assign final ranking positions.
    # ---------------------------------------------------------

    for rank, candidate in enumerate(ranked, start=1):
        candidate[rank_field] = rank
        candidate["ranking_stage"] = ranking_stage

    return ranked


def rerank_chunks(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int = DEFAULT_RERANK_CANDIDATES,
) -> list[dict[str, Any]]:
    """Rerank passage candidates with the local CPU cross-encoder.

    Original chunk fields, including source_spans and retrieval ranks, are
    retained. The cross-encoder score is a ranking signal, not a probability.
    """
    return _score_candidates(
        query=query,
        candidates=candidates,
        top_k=top_k,
        text_builder=_build_passage_text,
        score_field="reranker_score",
        rank_field="reranker_rank",
        ranking_stage="cross_encoder",
    )


def rerank_tables(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int = DEFAULT_RERANK_CANDIDATES,
) -> list[dict[str, Any]]:
    """Rerank structured table candidates using title, section and table text.

    Original table fields (including table_data, page_fragments and
    coordinates) are retained. The score is a ranking signal, not a
    calibrated relevance probability.
    """
    return _score_candidates(
        query=query,
        candidates=candidates,
        top_k=top_k,
        text_builder=_build_table_text,
        score_field="table_reranker_score",
        rank_field="table_reranker_rank",
        ranking_stage="table_cross_encoder",
    )


def rerank_documents(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int = DEFAULT_RERANK_CANDIDATES,
) -> list[dict[str, Any]]:
    """Score document-level title and abstract/summary against the query."""
    return _score_candidates(
        query=query,
        candidates=candidates,
        top_k=top_k,
        text_builder=_build_document_text,
        score_field="document_header_reranker_score",
        rank_field="document_header_reranker_rank",
        ranking_stage="document_cross_encoder",
    )


def rerank_figures(
    query: str,
    candidates: list[dict[str, Any]],
    top_k: int = DEFAULT_RERANK_CANDIDATES,
) -> list[dict[str, Any]]:
    """Rerank figure candidates on caption, citing sentences and description."""
    return _score_candidates(
        query=query,
        candidates=candidates,
        top_k=top_k,
        text_builder=_build_figure_text,
        score_field="figure_reranker_score",
        rank_field="figure_reranker_rank",
        ranking_stage="figure_cross_encoder",
    )
