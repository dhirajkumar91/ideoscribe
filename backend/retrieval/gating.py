"""Relevance gating, multi-signal document scoring, and query alignment checks."""

from __future__ import annotations

import re
from typing import Any

from database.search_repository import (
    extract_lexical_terms,
    normalize_lexical_query,
    partition_lexical_terms,
)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _extract_entity_terms(query: str, specific_terms: list[str]) -> set[str]:
    """Identify capitalized proper nouns / acronyms from the query."""
    if not isinstance(query, str) or not query.strip():
        return set()

    normalized = normalize_lexical_query(query)
    raw_tokens = re.findall(r"[A-Za-z0-9]+", normalized)
    specific_set = set(specific_terms)
    entities = set()

    for index, token in enumerate(raw_tokens):
        lower = token.lower()
        if lower not in specific_set:
            continue
        is_all_caps = len(token) >= 2 and token.isupper()
        is_non_initial_capital = index > 0 and token[0].isupper()
        if is_all_caps or is_non_initial_capital:
            entities.add(lower)

    return entities


def _term_matches_tokens(term: str, tokens: list[str], token_set: set[str]) -> bool:
    """Match a specific query term against document tokens with light stem tolerance."""
    if term in token_set:
        return True

    if len(term) >= 5:
        stem = term[:-1] if len(term) >= 7 and term.endswith("s") else term
        if any(tok.startswith(stem) for tok in tokens):
            return True

    if len(term) >= 6:
        prefix = term[: len(term) - 2]
        if len(prefix) >= 5 and any(tok.startswith(prefix) for tok in tokens):
            return True

    return False


def compute_document_alignment(
    query: str,
    title: str | None = None,
    abstract: str | None = None,
    summary_fallback: str | None = None,
    chunks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Measure specific query-term alignment across title, abstract, and chunks."""
    try:
        _, terms = extract_lexical_terms(query)
        specific_terms, generic_terms = partition_lexical_terms(terms)
    except ValueError:
        return {
            "specific_terms": [],
            "generic_terms": [],
            "specific_term_count": 0,
            "header_term_coverage": 1.0,
            "doc_term_coverage": 1.0,
            "unmatched_entity_terms": [],
        }

    entity_terms = _extract_entity_terms(query, specific_terms)

    header_parts = [title or "", abstract or "", summary_fallback or ""]
    header_normalized = normalize_lexical_query(" ".join(header_parts)).lower() if any(header_parts) else ""
    header_tokens = re.findall(r"[A-Za-z0-9]+", header_normalized)
    header_token_set = set(header_tokens)

    chunk_texts = [
        str(chunk.get("content") or "")
        for chunk in (chunks or [])
        if isinstance(chunk, dict) and chunk.get("content")
    ]
    doc_raw = " ".join([*header_parts, *chunk_texts])
    doc_normalized = normalize_lexical_query(doc_raw).lower() if doc_raw.strip() else ""
    doc_tokens = re.findall(r"[A-Za-z0-9]+", doc_normalized)
    doc_token_set = set(doc_tokens)

    header_hits = sum(
        1 for term in specific_terms
        if _term_matches_tokens(term, header_tokens, header_token_set)
    )
    doc_hits = sum(
        1 for term in specific_terms
        if _term_matches_tokens(term, doc_tokens, doc_token_set)
    )

    unmatched_entities = [
        term for term in specific_terms
        if term in entity_terms
        and not _term_matches_tokens(term, doc_tokens, doc_token_set)
    ]

    total = len(specific_terms)
    return {
        "specific_terms": specific_terms,
        "generic_terms": generic_terms,
        "specific_term_count": total,
        "header_term_coverage": header_hits / total if total else 1.0,
        "doc_term_coverage": doc_hits / total if total else 1.0,
        "unmatched_entity_terms": unmatched_entities,
    }


def best_semantic_similarity(chunks: list[dict[str, Any]]) -> float:
    """Return the highest semantic-search cosine similarity among a paper's chunks."""
    sims = [
        float(chunk["similarity_score"])
        for chunk in chunks
        if chunk.get("semantic_rank") is not None
        and _is_finite_number(chunk.get("similarity_score"))
    ]
    return max(sims) if sims else 0.0


def best_chunk_semantic_similarity(chunks: list[dict[str, Any]]) -> float:
    """Return the cosine similarity of the highest-reranked chunk, if semantic."""
    if not chunks:
        return 0.0
    top_chunk = chunks[0]
    if (
        top_chunk.get("semantic_rank") is not None
        and _is_finite_number(top_chunk.get("similarity_score"))
    ):
        return float(top_chunk["similarity_score"])
    return 0.0


def compute_document_relevance_score(
    chunks: list[dict[str, Any]],
    header_score: float | None = None,
    best_semantic_similarity: float = 0.0,
    alignment: dict[str, Any] | None = None,
) -> float | None:
    """Compute a document-level relevance score combining:
    1. Multi-passage cross-encoder evidence (with single-chunk uncertainty penalty)
    2. Title + abstract/summary cross-encoder alignment
    3. Semantic reinforcement and specific query-term alignment
    """
    scores = sorted(
        (
            float(chunk["reranker_score"])
            for chunk in chunks
            if _is_finite_number(chunk.get("reranker_score"))
        ),
        reverse=True,
    )

    if not scores:
        return None

    strongest = scores[0]
    supporting_scores = scores[:3]
    supporting_mean = sum(supporting_scores) / len(supporting_scores)
    passage_score = (0.6 * strongest) + (0.4 * supporting_mean)

    # A single weak/moderate chunk should not rank equal to multiple
    # independent supporting passages from the same paper.
    if len(scores) == 1 and strongest < 2.0:
        passage_score -= 1.0

    if _is_finite_number(header_score):
        base_score = (0.55 * passage_score) + (0.45 * float(header_score))
    else:
        base_score = passage_score

    sem_sim = (
        float(best_semantic_similarity)
        if _is_finite_number(best_semantic_similarity)
        else 0.0
    )
    semantic_bonus = max(0.0, sem_sim - 0.60) * 20.0

    alignment_adjustment = 0.0
    if isinstance(alignment, dict) and alignment.get("specific_term_count", 0) >= 2:
        header_cov = float(alignment.get("header_term_coverage", 0.0))
        doc_cov = float(alignment.get("doc_term_coverage", 0.0))
        alignment_adjustment += 1.5 * header_cov
        if header_cov == 0.0 and doc_cov < 0.5 and sem_sim < 0.72:
            alignment_adjustment -= 2.0

    return base_score + semantic_bonus + alignment_adjustment


def is_relevant_document(
    document_score: float | None,
    passage_score: float | None,
    header_score: float | None,
    best_sem_sim: float,
    best_chunk_sem_sim: float | None = None,
    alignment: dict[str, Any] | None = None,
) -> bool:
    """Apply multi-signal relevance gating to filter unrelated documents."""
    if document_score is None:
        return False

    if best_chunk_sem_sim is None:
        best_chunk_sem_sim = best_sem_sim

    hdr = float(header_score) if _is_finite_number(header_score) else float("-inf")
    psg = float(passage_score) if _is_finite_number(passage_score) else float("-inf")

    if float(document_score) < -8.5 and best_sem_sim < 0.72:
        return False

    # Enforce explicit entity/location alignment when specific capitalized query
    # constraints are absent everywhere in the document and semantic similarity
    # is below the paraphrase threshold.
    if isinstance(alignment, dict) and alignment.get("specific_term_count", 0) >= 2:
        unmatched_entities = alignment.get("unmatched_entity_terms") or []
        doc_cov = float(alignment.get("doc_term_coverage", 1.0))
        if (
            unmatched_entities
            and doc_cov < 1.0
            and best_sem_sim < 0.72
            and (psg < 0.0 or hdr < 3.0)
        ):
            return False

    # 1. Strong direct cross-encoder evidence on passages or title/abstract.
    # When title+abstract strongly disagrees (hdr < -9.5), require the
    # highest-scoring passage itself to have semantic corroboration (>= 0.62)
    # so lexical-only body matches cannot piggyback on another chunk's vector.
    strong_cross_encoder = (
        (psg >= -5.8 and (hdr >= -9.5 or best_chunk_sem_sim >= 0.62 or psg >= 0.0))
        or (hdr >= -5.5 and (best_sem_sim >= 0.55 or psg >= -6.0))
    )
    # 2. Moderate title/abstract alignment corroborated by semantic similarity.
    corroborated_header = hdr >= -8.0 and best_sem_sim >= 0.62 and psg >= -8.8
    # 3. High semantic conceptual alignment (handles synonym/paraphrase queries).
    strong_semantic = best_sem_sim >= 0.72 and max(psg, hdr) >= -11.0

    return strong_cross_encoder or corroborated_header or strong_semantic


def filter_relevant_passages(
    passages: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    """Retain the strongest passage and drop tangential low-scoring extras."""
    if not passages or limit <= 0:
        return []

    kept = [passages[0]]
    for passage in passages[1:]:
        if len(kept) >= limit:
            break
        reranker_score = passage.get("reranker_score")
        similarity_score = passage.get("similarity_score")
        has_reranker = _is_finite_number(reranker_score)
        has_sim = _is_finite_number(similarity_score)

        if not has_reranker:
            kept.append(passage)
            continue

        if float(reranker_score) >= -7.5 or (has_sim and float(similarity_score) >= 0.68):
            kept.append(passage)

    return kept


def is_relevant_table(
    table: dict[str, Any],
    qualified_doc_ids: set[str],
) -> bool:
    """Return True if a table is relevant and tied to a qualified paper."""
    doc_id = str(table.get("document_id"))
    if doc_id not in qualified_doc_ids:
        return False

    reranker_score = table.get("table_reranker_score")
    if not _is_finite_number(reranker_score):
        return False

    sim = (
        float(table["similarity_score"])
        if _is_finite_number(table.get("similarity_score"))
        else 0.0
    )
    has_lexical = table.get("lexical_rank") is not None

    if reranker_score >= -5.5 and (sim >= 0.55 or has_lexical):
        return True
    if sim >= 0.64 and reranker_score >= -9.0:
        return True
    return False


# Query words that ask for visual evidence ("architecture diagram of X",
# "accuracy curve", "chart of cases"). Figures are gated more leniently then.
_VISUAL_INTENT_PATTERN = re.compile(
    r"\b(fig(ure)?s?|charts?|graphs?|plots?|diagrams?|curves?|visuali[sz]\w*|"
    r"architectures?|flow\s*charts?|flowcharts?|pipelines?|frameworks?|"
    r"histograms?|images?|illustrations?|trends?|schematics?)\b",
    re.IGNORECASE,
)


def has_visual_intent(query: str) -> bool:
    """True when the query asks for something typically shown in a figure."""
    return bool(_VISUAL_INTENT_PATTERN.search(query or ""))


def is_relevant_figure(
    figure: dict[str, Any],
    qualified_doc_ids: set[str],
    visual_intent: bool = False,
) -> bool:
    """
    Return True if a retrieved figure is relevant and belongs to a qualified
    paper. Mirrors the table gate; captions are short, so a lexical match or
    a strong embedding similarity is required alongside the reranker score.
    """
    if str(figure.get("document_id")) not in qualified_doc_ids:
        return False

    reranker_score = figure.get("figure_reranker_score")
    if not _is_finite_number(reranker_score):
        return False

    sim = (
        float(figure["similarity_score"])
        if _is_finite_number(figure.get("similarity_score"))
        else 0.0
    )
    has_lexical = figure.get("lexical_rank") is not None

    # Asking for a chart/diagram earns figures one extra point of slack.
    slack = 1.0 if visual_intent else 0.0

    if reranker_score >= -5.5 - slack and (sim >= 0.55 or has_lexical):
        return True
    if sim >= 0.64 - slack * 0.02 and reranker_score >= -9.0 - slack:
        return True
    return False


# A paper that lacks a query word which every top paper has in its title
# or abstract ("dysarthria", for "dysarthria detection using machine
# learning") is about something else ("COVID-19 and Tuberculosis Detection
# Using ... Machine Learning") when it also scores far below them. Both
# signals are needed: a paper that only words the topic differently still
# scores high, or is close in meaning, and stays.
SHARED_TERM_TOP_DOCUMENTS = 3
SHARED_TERM_SCORE_SHARE = 0.5
SHARED_TERM_PARAPHRASE_SIMILARITY = 0.72


def _document_score(document: dict[str, Any]) -> float | None:
    for field in ("document_relevance_score", "reranker_score"):
        if _is_finite_number(document.get(field)):
            return float(document[field])
    return None


def _tokens_of(*texts: Any) -> tuple[list[str], set[str]]:
    joined = " ".join(str(text or "") for text in texts)
    tokens = re.findall(r"[A-Za-z0-9]+", normalize_lexical_query(joined).lower()) if joined.strip() else []
    return tokens, set(tokens)


def _passage_texts(document: dict[str, Any]) -> list[str]:
    texts = []
    for passage in document.get("relevant_passages") or []:
        if not isinstance(passage, dict):
            continue
        texts.append(passage.get("text") or passage.get("content") or "")
        texts.extend(block.get("text") or "" for block in passage.get("blocks") or [] if isinstance(block, dict))
    return texts


def shared_query_terms(query: str, documents: list[dict[str, Any]]) -> list[str]:
    """Specific query words found in the title or abstract of every one of the
    top documents (documents sorted best first)."""
    try:
        _, terms = extract_lexical_terms(query)
        specific_terms, _ = partition_lexical_terms(terms)
    except ValueError:
        return []
    top = documents[:SHARED_TERM_TOP_DOCUMENTS]
    if len(specific_terms) < 2 or len(top) < 2:
        return []
    headers = [_tokens_of(document.get("title"), document.get("abstract")) for document in top]
    return [
        term for term in specific_terms
        if all(_term_matches_tokens(term, tokens, token_set) for tokens, token_set in headers)
    ]


def drop_documents_missing_shared_terms(query: str, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop far-weaker documents that lack a query word all top documents share.

    ``documents`` must be sorted best first; the order is kept.
    """
    shared = shared_query_terms(query, documents)
    top_score = _document_score(documents[0]) if documents else None
    if not shared or top_score is None or top_score <= 0:
        return documents
    kept = list(documents[:SHARED_TERM_TOP_DOCUMENTS])
    for document in documents[SHARED_TERM_TOP_DOCUMENTS:]:
        score = _document_score(document)
        similarity = document.get("similarity_score")
        close_in_meaning = (
            _is_finite_number(similarity)
            and document.get("semantic_rank") is not None
            and float(similarity) >= SHARED_TERM_PARAPHRASE_SIMILARITY
        )
        tokens, token_set = _tokens_of(document.get("title"), document.get("abstract"), *_passage_texts(document))
        missing = [term for term in shared if not _term_matches_tokens(term, tokens, token_set)]
        weak = score is None or score < SHARED_TERM_SCORE_SHARE * top_score
        if missing and weak and not close_in_meaning:
            continue
        kept.append(document)
    return kept


# Below this document score a paper does not cover the query: when the
# library has no paper on a topic, the closest ones score under it and
# the search says so instead of showing them. Measured on
# evaluation/eval_dataset.json plus spot checks: relevant papers scored
# 6.4-15.1, papers for topics the library lacks at most 1.5.
MIN_DOCUMENT_SCORE = 3.0


def drop_weak_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop documents scoring under MIN_DOCUMENT_SCORE (unscored ones stay)."""
    return [
        document for document in documents
        if (score := _document_score(document)) is None or score >= MIN_DOCUMENT_SCORE
    ]
