"""Parallel Exa + Brave + conditional Tavily + selective Jina Reader orchestrator."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from research_core.services.copilot.research_search import EvidenceCitation
from research_core.services.search_orchestrator.brave import BraveSearchAdapter
from research_core.services.search_orchestrator.exa import ExaSearchAdapter
from research_core.services.search_orchestrator.jina_reader import JinaReaderClient
from research_core.services.search_orchestrator.schemas import (
    CoverageAssessment,
    OrchestratedSearchResponse,
    SearchResult,
    extract_doi,
    normalize_canonical_url,
    parse_published_datetime,
)
from research_core.services.web_search import WebSearchError, WebSearchService
from search.search_orchestrator import SearchOrchestrator as AcademicSearchOrchestrator

logger = logging.getLogger(__name__)


def deduplicate_results(items: list[SearchResult]) -> list[SearchResult]:
    """Deduplicate cleanly by canonical/normalized URL, DOI, or content hash—never by title alone."""
    merged: list[SearchResult] = []
    by_url: dict[str, SearchResult] = {}
    by_doi: dict[str, SearchResult] = {}
    by_hash: dict[str, SearchResult] = {}

    for item in items:
        norm = item.normalized_url or normalize_canonical_url(item.url)
        if not norm and not item.doi:
            continue
        existing = (
            by_url.get(norm)
            or (by_doi.get(item.doi) if item.doi else None)
            or (by_hash.get(item.content_hash) if item.content_hash else None)
        )
        if existing is not None:
            for p in item.providers_found_by or [item.source_provider]:
                if p and p not in existing.providers_found_by:
                    existing.providers_found_by.append(p)
            if not existing.content and item.content:
                existing.content = item.content
                existing.content_hash = item.content_hash
            if not existing.snippet and item.snippet:
                existing.snippet = item.snippet
            if not existing.doi and item.doi:
                existing.doi = item.doi
            if not existing.published_at and item.published_at:
                existing.published_at = item.published_at
            continue

        merged.append(item)
        if norm:
            by_url[norm] = item
        if item.doi:
            by_doi[item.doi] = item
        if item.content_hash:
            by_hash[item.content_hash] = item

    return merged


def assess_coverage(
    results: list[SearchResult],
    *,
    min_unique_sources: int = 5,
    provider_errors: dict[str, str] | None = None,
) -> CoverageAssessment:
    """Deterministic coverage evaluator (never fires extra LLM calls)."""
    errors = dict(provider_errors or {})
    domains = {r.domain for r in results if r.domain}
    dated = sum(1 for r in results if r.published_at is not None)
    scholarly = sum(1 for r in results if r.source_type == "scholarly")
    reasons: list[str] = []

    if len(results) < min_unique_sources:
        reasons.append(f"unique_sources ({len(results)}) < target ({min_unique_sources})")
    if errors and not results:
        reasons.append("primary_providers_failed")
    if results and len(domains) < min(2, len(results)):
        reasons.append("low_domain_diversity")

    adequate = len(results) >= min_unique_sources and not (errors and not results)
    fallback_needed = len(results) == 0 or (bool(errors) and len(results) < min_unique_sources) or (len(results) < max(2, min_unique_sources // 2))
    return CoverageAssessment(
        unique_source_count=len(results),
        domain_diversity_count=len(domains),
        dated_source_count=dated,
        scholarly_count=scholarly,
        non_scholarly_count=max(0, len(results) - scholarly),
        provider_errors=errors,
        adequate=adequate,
        fallback_recommended=fallback_needed,
        reasons=reasons,
    )


class ResearchSearchOrchestrator:
    """Coordinates Exa, Brave, conditional Tavily fallback, Jina Reader, and academic search."""

    def __init__(
        self,
        *,
        exa: ExaSearchAdapter | None = None,
        brave: BraveSearchAdapter | None = None,
        tavily_service: WebSearchService | None = None,
        jina: JinaReaderClient | None = None,
        academic_orchestrator: AcademicSearchOrchestrator | None = None,
    ) -> None:
        self.exa = exa or ExaSearchAdapter()
        self.brave = brave or BraveSearchAdapter()
        self.tavily_service = tavily_service
        self.jina = jina or JinaReaderClient()
        self.academic = academic_orchestrator

    def _run_tavily_fallback(self, query: str, max_results: int) -> list[SearchResult]:
        svc = self.tavily_service or WebSearchService(provider="tavily")
        payload = svc.search(query, max_results=min(max_results, 8))
        raw_items = payload.get("results") if isinstance(payload, dict) else (payload or [])
        out: list[SearchResult] = []
        for item in raw_items:
            raw_url = str(item.get("url") or "").strip()
            norm = normalize_canonical_url(raw_url)
            if not norm:
                continue
            domain = urlparse(norm).netloc
            snippet = SearchResult.clean_external(item.get("snippet") or "", max_len=600)
            doi = extract_doi(None, raw_url, f"{item.get('title', '')} {snippet}")
            out.append(
                SearchResult(
                    source_provider="tavily",
                    providers_found_by=["tavily"],
                    url=raw_url,
                    normalized_url=norm,
                    canonical_url=norm,
                    doi=doi,
                    title=SearchResult.clean_external(item.get("title") or domain, max_len=300),
                    snippet=snippet or None,
                    highlights=[snippet] if snippet else [],
                    published_at=parse_published_datetime(item.get("published_date")),
                    domain=domain,
                    source_type="scholarly" if doi else "web",
                )
            )
        return out

    def _run_academic(self, query: str, max_results: int) -> tuple[list[SearchResult], str | None]:
        orch = self.academic or AcademicSearchOrchestrator()
        try:
            raw = orch.search(query, max_results=max_results)
        except Exception as exc:
            return [], f"academic:{type(exc).__name__}"
        out: list[SearchResult] = []
        for p in raw.get("papers") or []:
            doi = extract_doi(p.get("doi"), str(p.get("source_url") or ""), "")
            raw_url = str(p.get("source_url") or p.get("pdf_url") or (f"https://doi.org/{doi}" if doi else "")).strip()
            norm = normalize_canonical_url(raw_url)
            if not norm and not doi:
                continue
            domain = urlparse(norm).netloc if norm else "doi.org"
            snippet = SearchResult.clean_external(p.get("abstract") or "", max_len=600)
            src_name = str(p.get("source_name") or "academic").lower()
            out.append(
                SearchResult(
                    source_provider=src_name,
                    providers_found_by=[src_name],
                    url=raw_url or f"https://doi.org/{doi}",
                    normalized_url=norm,
                    canonical_url=norm,
                    doi=doi,
                    title=SearchResult.clean_external(p.get("title") or "Untitled Paper", max_len=300),
                    snippet=snippet or None,
                    published_at=parse_published_datetime(p.get("year")),
                    domain=domain,
                    source_type="scholarly",
                    provider_metadata={
                        "authors": list(p.get("authors") or [])[:8],
                        "venue": p.get("venue") or p.get("journal") or src_name,
                    },
                )
            )
        errs = raw.get("errors") or []
        return out, (", ".join(str(e) for e in errs) if errs else None)

    def search(
        self,
        query: str,
        *,
        mode: str | None = None,
        include_academic: bool = False,
        fetch_content_with_jina: bool | None = None,
    ) -> OrchestratedSearchResponse:
        from research_core.config import PlatformSettings

        cfg = PlatformSettings.from_env().search_orchestration
        active_mode = (mode or cfg.mode or "standard").strip().lower()
        if active_mode not in {"quick", "standard", "deep_research"}:
            active_mode = "standard"

        providers_to_run: list[str] = []
        if active_mode == "quick":
            if self.exa.is_configured:
                providers_to_run = ["exa"]
            elif self.brave.is_configured:
                providers_to_run = ["brave"]
        else:
            if self.exa.is_configured and self.brave.is_configured and cfg.exa_brave_parallel:
                providers_to_run = ["exa", "brave"]
            else:
                if self.exa.is_configured:
                    providers_to_run.append("exa")
                if self.brave.is_configured:
                    providers_to_run.append("brave")

        all_results: list[SearchResult] = []
        errors: dict[str, str] = {}
        invoked: list[str] = []

        if providers_to_run:
            max_workers = min(len(providers_to_run), max(1, cfg.max_parallel_queries))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futs = {}
                for pname in providers_to_run:
                    invoked.append(pname)
                    if pname == "exa":
                        futs[pool.submit(self.exa.search, query, include_text=(active_mode != "quick"))] = "exa"
                    elif pname == "brave":
                        futs[pool.submit(self.brave.search, query)] = "brave"
                for fut in as_completed(futs, timeout=cfg.total_timeout_seconds):
                    pname = futs[fut]
                    try:
                        all_results.extend(fut.result() or [])
                    except WebSearchError as exc:
                        errors[pname] = f"{exc.category}: {exc}"
                    except Exception as exc:
                        errors[pname] = f"provider_unavailable: {type(exc).__name__}"

        if include_academic or active_mode == "deep_research":
            acad_res, acad_err = self._run_academic(query, max_results=6)
            if acad_res:
                invoked.append("academic")
                all_results.extend(acad_res)
            if acad_err:
                errors["academic"] = acad_err

        deduped = deduplicate_results(all_results)
        coverage = assess_coverage(
            deduped,
            min_unique_sources=cfg.min_unique_relevant_sources,
            provider_errors=errors,
        )

        # Conditional Tavily fallback ONLY when Exa+Brave unavailable/failed or coverage inadequate.
        fallback_triggered = False
        tavily_configured = bool(cfg.tavily_api_key) or (self.tavily_service is not None)
        should_fallback = (
            cfg.tavily_fallback
            and tavily_configured
            and cfg.max_fallback_attempts >= 1
            and (not providers_to_run or coverage.fallback_recommended)
        )
        if should_fallback:
            try:
                fallback_triggered = True
                invoked.append("tavily")
                t_res = self._run_tavily_fallback(query, cfg.tavily_max_results)
                deduped = deduplicate_results(deduped + t_res)
            except WebSearchError as exc:
                errors["tavily"] = f"{exc.category}: {exc}"
            except Exception as exc:
                errors["tavily"] = f"provider_unavailable: {type(exc).__name__}"
            coverage = assess_coverage(
                deduped,
                min_unique_sources=cfg.min_unique_relevant_sources,
                provider_errors=errors,
            )

        deduped = deduped[: cfg.max_total_results]

        # Selective Jina Reader content enrichment for missing/incomplete pages.
        use_jina = cfg.jina_enabled if fetch_content_with_jina is None else fetch_content_with_jina
        jina_urls: list[str] = []
        if use_jina and active_mode != "quick" and deduped:
            jina_urls = self.jina.enrich_missing(
                deduped,
                max_fetches=(3 if active_mode == "deep_research" else 2),
            )

        return OrchestratedSearchResponse(
            query=query,
            mode=active_mode,
            providers_invoked=invoked,
            fallback_triggered=fallback_triggered,
            jina_fetched_urls=jina_urls,
            results=deduped,
            coverage=coverage,
            errors=errors,
            telemetry={"retrieved_at": datetime.now(timezone.utc).isoformat()},
        )

    @staticmethod
    def to_evidence_citations(response: OrchestratedSearchResponse) -> list[EvidenceCitation]:
        """Convert grounded SearchResult ledger items into EvidenceCitation records."""
        out: list[EvidenceCitation] = []
        for item in response.results:
            meta = item.provider_metadata or {}
            out.append(
                EvidenceCitation(
                    source_title=item.title,
                    authors=list(meta.get("authors") or []),
                    publication_year=str(item.published_at.year) if item.published_at else None,
                    publisher_or_repo=str(meta.get("venue") or item.domain or item.source_provider),
                    url=item.url,
                    doi=item.doi,
                    retrieved_date=item.retrieved_at.isoformat(),
                    extracted_passage=item.snippet or (item.content[:400] if item.content else ""),
                    evidence_type="indirect_evidence",
                    stance="neutral",
                    source_provider=item.source_provider,
                    is_peer_reviewed=None,
                )
            )
        return out
