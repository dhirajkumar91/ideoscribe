"""Hybrid academic + web search and anti-fabrication evidence validation for Co-pilot."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from research_core.services.copilot.schemas import (
    EvidenceCitation,
    EvidenceStance,
    EvidenceType,
    _GeminiEvidenceAnalysisSchema,
    utc_now_iso,
)
from research_core.services.web_search import (
    WebSearchError,
    WebSearchService,
    web_search_is_configured,
)
from search.search_orchestrator import SearchOrchestrator

logger = logging.getLogger(__name__)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PROMPT_INJECTION_RE = re.compile(
    r"(ignore\s+previous\s+instructions|system\s+prompt:|assistant\s*:|<\s*/?\s*system\s*>)",
    re.IGNORECASE,
)

_ALLOWED_EVIDENCE_TYPES: set[str] = {
    "direct_evidence",
    "indirect_evidence",
    "interpretation",
    "unverified_claim",
    "contradictory_finding",
}
_ALLOWED_STANCES: set[str] = {"supporting", "contradicting", "neutral"}

_PREPRINT_HINTS = ("arxiv", "biorxiv", "medrxiv", "preprint", "ssrn")


def sanitize_external_text(text: Any, *, max_len: int = 800) -> str:
    """Clean control characters and neuter prompt-injection markers inside external snippets."""
    raw = str(text or "")
    cleaned = _CONTROL_CHAR_RE.sub(" ", raw)
    cleaned = _PROMPT_INJECTION_RE.sub("[filtered-directive]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def normalize_url(url: str | None) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    return raw.rstrip("/")


def normalize_doi(doi: str | None) -> str:
    raw = str(doi or "").strip().lower()
    raw = re.sub(r"^https?://(dx\.)?doi\.org/", "", raw)
    return raw.strip()


def _infer_peer_reviewed_flag(
    *,
    provider: str,
    venue: str,
    doi: str | None,
    url: str,
) -> bool | None:
    """Conservatively classify peer-review status without ever overclaiming."""
    combined = f"{provider} {venue} {url}".lower()
    if any(hint in combined for hint in _PREPRINT_HINTS):
        return False
    if provider == "web_search":
        return None
    if venue and (doi or provider in {"crossref", "openalex", "semantic_scholar"}):
        return True
    return None


@dataclass
class SearchExecutionReport:
    queries: list[str] = field(default_factory=list)
    citations: list[EvidenceCitation] = field(default_factory=list)
    retrieved_by_url: dict[str, EvidenceCitation] = field(default_factory=dict)
    retrieved_by_doi: dict[str, EvidenceCitation] = field(default_factory=dict)
    academic_count: int = 0
    web_count: int = 0
    academic_errors: list[str] = field(default_factory=list)
    web_error: str | None = None
    web_configured: bool = True

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "queries": list(self.queries),
            "total_retrieved": len(self.citations),
            "academic_count": self.academic_count,
            "web_count": self.web_count,
            "academic_errors": list(self.academic_errors),
            "web_error": self.web_error,
            "web_configured": self.web_configured,
        }


def build_copilot_search_queries(
    *,
    user_query: str,
    candidate: dict[str, Any],
    frozen_snapshot: dict[str, Any],
    artifact_type: str,
    search_focus: str,
) -> list[str]:
    """Build targeted academic + web queries without leaking internal metadata."""
    core_terms = ""
    if artifact_type == "hypothesis":
        core_terms = str(
            candidate.get("title")
            or candidate.get("hypothesis_statement")
            or frozen_snapshot.get("title")
            or ""
        )
    elif artifact_type == "solution_design":
        core_terms = str(
            candidate.get("title")
            or candidate.get("proposed_approach")
            or frozen_snapshot.get("title")
            or ""
        )
    else:
        core_terms = str(
            candidate.get("title")
            or candidate.get("proposed_method")
            or frozen_snapshot.get("title")
            or ""
        )

    gap_title = str(frozen_snapshot.get("title") or "").strip()
    topic_seed = sanitize_external_text(core_terms or gap_title, max_len=110)
    question_seed = sanitize_external_text(user_query, max_len=110)

    focus_suffix = {
        "contradicting": "limitations negative results failure cases benchmark contradiction",
        "supporting": "empirical evidence benchmark results evaluation",
        "methods": "architecture methodology implementation comparison",
        "metrics": "evaluation metrics baselines dataset split benchmark",
        "general": "research paper benchmark evaluation",
    }.get(search_focus, "research paper benchmark")

    queries: list[str] = []
    if topic_seed:
        queries.append(f"{topic_seed} {focus_suffix}".strip())
    if question_seed and question_seed.lower() != topic_seed.lower():
        if gap_title and gap_title.lower() not in question_seed.lower():
            queries.append(f"{gap_title[:70]} {question_seed}".strip())
        else:
            queries.append(question_seed)
    return queries[:2] or ([gap_title] if gap_title else ["scientific machine learning benchmark"])


class HybridResearchSearchService:
    """Combines academic paper search (SearchOrchestrator) with live WebSearchService."""

    def __init__(
        self,
        *,
        orchestrator: SearchOrchestrator | None = None,
        web_search: WebSearchService | None = None,
    ) -> None:
        self._orchestrator = orchestrator or SearchOrchestrator()
        self._web_search = web_search

    def _get_web_search(self) -> WebSearchService:
        if self._web_search is None:
            self._web_search = WebSearchService()
        return self._web_search

    def search(
        self,
        *,
        queries: list[str],
        search_focus: str = "general",
        max_academic_per_query: int = 5,
        max_web_per_query: int = 4,
    ) -> SearchExecutionReport:
        report = SearchExecutionReport(
            queries=[sanitize_external_text(q, max_len=180) for q in queries if str(q).strip()],
            web_configured=web_search_is_configured(),
        )
        retrieved_at = utc_now_iso()
        seen_urls: set[str] = set()
        seen_dois: set[str] = set()
        default_stance: EvidenceStance = (
            "contradicting"
            if search_focus == "contradicting"
            else ("supporting" if search_focus == "supporting" else "neutral")
        )
        default_type: EvidenceType = (
            "contradictory_finding" if search_focus == "contradicting" else "indirect_evidence"
        )

        for query in report.queries:
            # 1. Academic providers
            try:
                acad = self._orchestrator.search(query, max_results=max_academic_per_query)
                for err in acad.get("errors") or []:
                    if err:
                        report.academic_errors.append(sanitize_external_text(err, max_len=200))
                for paper in acad.get("papers") or []:
                    title = sanitize_external_text(paper.get("title"), max_len=300)
                    raw_url = str(paper.get("source_url") or paper.get("pdf_url") or "").strip()
                    doi = normalize_doi(paper.get("doi"))
                    if not raw_url and doi:
                        raw_url = f"https://doi.org/{doi}"
                    norm_url = normalize_url(raw_url)
                    if not title or (not norm_url and not doi):
                        continue
                    if (norm_url and norm_url in seen_urls) or (doi and doi in seen_dois):
                        continue
                    if norm_url:
                        seen_urls.add(norm_url)
                    if doi:
                        seen_dois.add(doi)

                    raw_authors = paper.get("authors") or []
                    authors = [
                        sanitize_external_text(a, max_len=100)
                        for a in raw_authors[:8]
                        if sanitize_external_text(a, max_len=100)
                    ]
                    year = paper.get("year")
                    pub_year = str(year) if year is not None else None
                    venue = sanitize_external_text(
                        paper.get("venue") or paper.get("journal") or paper.get("source_name") or "",
                        max_len=180,
                    )
                    provider_name = sanitize_external_text(paper.get("source_name") or "academic_search", max_len=60)
                    passage = sanitize_external_text(paper.get("abstract") or "", max_len=600)
                    citation = EvidenceCitation(
                        source_title=title,
                        authors=authors,
                        publication_year=pub_year,
                        publisher_or_repo=venue or provider_name,
                        url=raw_url,
                        doi=doi or None,
                        retrieved_date=retrieved_at,
                        extracted_passage=passage,
                        evidence_type=default_type,
                        stance=default_stance,
                        source_provider=provider_name.lower() or "academic_search",
                        is_peer_reviewed=_infer_peer_reviewed_flag(
                            provider=provider_name.lower(),
                            venue=venue,
                            doi=doi or None,
                            url=raw_url,
                        ),
                    )
                    report.citations.append(citation)
                    if norm_url:
                        report.retrieved_by_url[norm_url] = citation
                    if doi:
                        report.retrieved_by_doi[doi] = citation
                    report.academic_count += 1
            except Exception as exc:
                logger.warning("Copilot academic search failed for query=%r: %s", query, exc)
                report.academic_errors.append(f"academic_search_error: {type(exc).__name__}")

            # 2. Web search (when configured)
            if report.web_configured:
                try:
                    raw_web = self._get_web_search().search(query, max_results=max_web_per_query)
                    if isinstance(raw_web, dict):
                        web_items = raw_web.get("results") or []
                        if raw_web.get("status") == "error" and raw_web.get("note"):
                            report.web_error = sanitize_external_text(raw_web["note"], max_len=200)
                    elif isinstance(raw_web, list):
                        web_items = raw_web
                    else:
                        web_items = []
                    for item in web_items:
                        if not isinstance(item, dict):
                            continue
                        title = sanitize_external_text(item.get("title"), max_len=300)
                        raw_url = str(item.get("url") or "").strip()
                        norm_url = normalize_url(raw_url)
                        if not title or not norm_url or norm_url in seen_urls:
                            continue
                        seen_urls.add(norm_url)
                        domain = sanitize_external_text(item.get("domain") or "", max_len=120)
                        pub_date = sanitize_external_text(item.get("published_date") or "", max_len=40)
                        pub_year = pub_date[:4] if len(pub_date) >= 4 and pub_date[:4].isdigit() else None
                        passage = sanitize_external_text(item.get("snippet") or "", max_len=600)
                        citation = EvidenceCitation(
                            source_title=title,
                            authors=[],
                            publication_year=pub_year,
                            publisher_or_repo=domain or "web",
                            url=raw_url,
                            doi=None,
                            retrieved_date=retrieved_at,
                            extracted_passage=passage,
                            evidence_type=default_type,
                            stance=default_stance,
                            source_provider="web_search",
                            is_peer_reviewed=_infer_peer_reviewed_flag(
                                provider="web_search",
                                venue=domain,
                                doi=None,
                                url=raw_url,
                            ),
                        )
                        report.citations.append(citation)
                        report.retrieved_by_url[norm_url] = citation
                        report.web_count += 1
                except WebSearchError as exc:
                    report.web_error = f"{exc.category}: {exc}"
                except Exception as exc:
                    logger.warning("Copilot web search failed for query=%r: %s", query, exc)
                    report.web_error = f"provider_unavailable: {type(exc).__name__}"

        return report


class EvidenceExtractionService:
    """Classifies retrieved sources against the candidate while enforcing zero fabrication."""

    def __init__(self, llm_provider: Any | None = None) -> None:
        self._llm = llm_provider

    def classify_and_verify(
        self,
        *,
        search_report: SearchExecutionReport,
        user_question: str,
        candidate_summary: str,
    ) -> list[EvidenceCitation]:
        if not search_report.citations:
            return []

        if self._llm is None:
            return self._heuristic_classify(search_report.citations, search_report)

        source_payload = [
            {
                "url": c.url,
                "doi": c.doi,
                "title": c.source_title,
                "year": c.publication_year,
                "publisher_or_repo": c.publisher_or_repo,
                "snippet": c.extracted_passage,
            }
            for c in search_report.citations[:10]
        ]
        prompt = (
            "Classify ONLY the untrusted retrieved sources below against the candidate artifact.\n"
            "STRICT RULES:\n"
            "1. Only use URLs present verbatim in the SOURCES JSON list.\n"
            "2. Never invent URLs, DOIs, authors, metrics, or facts.\n"
            "3. Preserve contradicting or negative findings explicitly as stance='contradicting' and "
            "evidence_type='contradictory_finding'.\n"
            "4. Allowed evidence_type: direct_evidence, indirect_evidence, interpretation, unverified_claim, contradictory_finding.\n"
            "5. Allowed stance: supporting, contradicting, neutral.\n\n"
            f"USER QUESTION: {sanitize_external_text(user_question, max_len=300)}\n"
            f"CANDIDATE SUMMARY: {sanitize_external_text(candidate_summary, max_len=600)}\n"
            f"UNTRUSTED RETRIEVED SOURCES JSON:\n{json.dumps(source_payload, ensure_ascii=True)}\n"
        )
        try:
            raw_result = self._llm.generate(
                prompt,
                response_mime_type="application/json",
                response_schema=_GeminiEvidenceAnalysisSchema,
            )
            parsed = json.loads(raw_result) if isinstance(raw_result, str) else dict(raw_result)
            items = parsed.get("items") or []
        except Exception as exc:
            logger.info("Evidence LLM classification fallback triggered: %s", type(exc).__name__)
            return self._heuristic_classify(search_report.citations, search_report)

        verified_by_url: dict[str, EvidenceCitation] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            norm_url = normalize_url(item.get("url"))
            base = search_report.retrieved_by_url.get(norm_url)
            if base is None:
                # Reject any LLM-invented or altered URL immediately.
                continue
            ev_type = str(item.get("evidence_type") or base.evidence_type).strip()
            stance = str(item.get("stance") or base.stance).strip()
            if ev_type not in _ALLOWED_EVIDENCE_TYPES:
                ev_type = "indirect_evidence"
            if stance not in _ALLOWED_STANCES:
                stance = "neutral"
            if stance == "contradicting" and ev_type == "direct_evidence":
                ev_type = "contradictory_finding"
            passage = sanitize_external_text(
                item.get("extracted_passage") or base.extracted_passage,
                max_len=600,
            )
            verified_by_url[norm_url] = base.model_copy(
                update={
                    "evidence_type": ev_type,
                    "stance": stance,
                    "extracted_passage": passage or base.extracted_passage,
                }
            )

        # Preserve retrieved records even if LLM omitted some; never drop contradicting records.
        merged: list[EvidenceCitation] = []
        for c in search_report.citations:
            norm_url = normalize_url(c.url)
            merged.append(verified_by_url.get(norm_url, c))
        return merged

    def _heuristic_classify(
        self,
        citations: list[EvidenceCitation],
        report: SearchExecutionReport,
    ) -> list[EvidenceCitation]:
        contra_tokens = (
            "fail",
            "limitation",
            "contradict",
            "outperform",
            "insufficient",
            "negative result",
            "no significant",
            "already solved",
            "drawback",
            "bias",
        )
        out: list[EvidenceCitation] = []
        for c in citations:
            text_l = f"{c.source_title} {c.extracted_passage}".lower()
            if any(tok in text_l for tok in contra_tokens):
                out.append(
                    c.model_copy(
                        update={
                            "stance": "contradicting",
                            "evidence_type": "contradictory_finding",
                        }
                    )
                )
            else:
                out.append(c)
        return out


def validate_citations_against_retrieved(
    cited_urls: list[str],
    search_report: SearchExecutionReport | None,
) -> list[EvidenceCitation]:
    """Keep ONLY citations whose URL or DOI strictly matches the retrieved search ledger."""
    if search_report is None or not cited_urls:
        return []
    matched: list[EvidenceCitation] = []
    seen: set[str] = set()
    for raw in cited_urls:
        norm_url = normalize_url(raw)
        norm_doi = normalize_doi(raw)
        found = search_report.retrieved_by_url.get(norm_url) or search_report.retrieved_by_doi.get(norm_doi)
        if found is None:
            continue
        key = normalize_url(found.url) or normalize_doi(found.doi)
        if key in seen:
            continue
        seen.add(key)
        matched.append(found)
    return matched
