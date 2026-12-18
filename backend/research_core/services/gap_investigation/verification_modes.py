"""Three-mode gap verification engine (LLM critique, Web research, Combined synthesis).

Reuses Phase 1 GapVerificationService candidate retrieval and provenance
validation rather than duplicating literature or web search plumbing.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError

from research_core.exceptions import AnalysisParsingError, ResearchInputValidationError
from research_core.ownership import OwnershipContext
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.lifecycle import (
    GapVerificationInput,
    ProvenanceEvidenceRecord,
    utc_now_iso,
)
from research_core.services.gap_verification.service import GapVerificationService
from research_core.services.web_search import WebSearchService
from research_core.utils.json_parser import parse_json_response


class _LLMCritiqueOutput(BaseModel):
    verification_status: str = "inconclusive"
    summary: str
    unsupported_assumptions: list[str] = Field(default_factory=list)
    ambiguous_wording: list[str] = Field(default_factory=list)
    possible_counterexamples: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)
    scope_assessment: str = "balanced"
    additional_evidence_needed: list[str] = Field(default_factory=list)
    verification_questions: list[str] = Field(default_factory=list)
    recommended_revised_statement: str | None = None
    confidence_explanation: str = ""
    limitations: list[str] = Field(default_factory=list)


class _CombinedVerificationDraft(BaseModel):
    verification_status: str = "inconclusive"
    novelty_verdict: str = "requires_further_verification"
    summary: str
    verification_questions: list[str] = Field(default_factory=list)
    already_solved_papers: list[str] = Field(default_factory=list)
    competing_approaches: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)
    evidence: list[ProvenanceEvidenceRecord] = Field(default_factory=list)
    recommended_revised_statement: str | None = None
    confidence_explanation: str = ""
    outstanding_questions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class GapVerificationModesService:
    """Implements Mode A (llm), Mode B (web), and Mode C (combined) verification."""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        *,
        literature_search_fn: Callable[[str, int], dict[str, Any]] | None = None,
        web_search_service: WebSearchService | None = None,
    ) -> None:
        self.provider = provider
        self._lit_fn = literature_search_fn
        self._web_service = web_search_service

    def _base_service(self) -> GapVerificationService:
        if self.provider is None:
            raise ResearchInputValidationError("An LLM provider is required to run gap verification.")
        return GapVerificationService(
            self.provider,
            literature_search_fn=self._lit_fn,
            web_search_service=self._web_service,
        )

    def _construct_queries(
        self,
        gap: dict[str, Any],
        custom_queries: list[str] | None = None,
        *,
        focus_contradictions: bool = True,
    ) -> list[str]:
        cleaned = [q.strip() for q in (custom_queries or []) if q and q.strip()]
        if cleaned:
            return cleaned[:6]
        title = str(gap.get("title") or "").strip()
        desc = str(gap.get("description") or "")[:140].strip()
        queries = [
            f"{title} benchmark limitations".strip(),
            f"{title} {desc[:90]}".strip(),
        ]
        if focus_contradictions:
            queries.append(f"{title} solved comparison state of the art".strip())
            queries.append(f"{title} counterexample critique".strip())
        return [q for q in dict.fromkeys(queries) if q]

    def verify_mode_a_llm(
        self,
        gap: dict[str, Any],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Mode A: Critical analysis using gap statement and originating paper evidence only."""
        if self.provider is None:
            raise ResearchInputValidationError("LLM provider is required for Mode A verification.")

        evidence_in = gap.get("evidence_summary") or []
        papers = gap.get("originating_papers") or []
        schema = _LLMCritiqueOutput.model_json_schema()
        prompt = (
            "You are critically auditing a candidate research gap using ONLY its statement and "
            "originating-paper evidence (no external live search was performed).\n"
            "STRICT RULES:\n"
            "1. Do NOT treat LLM confidence or internal reasoning as proof of field-wide novelty.\n"
            "2. Identify unsupported assumptions, ambiguous wording, potential counterexamples visible in "
            "the originating evidence, alternative interpretations, and whether scope is too broad or too narrow.\n"
            "3. Specify concrete additional external evidence required before finalizing.\n\n"
            f"GAP ID: {gap.get('external_gap_key')}\n"
            f"TITLE: {gap.get('title')}\n"
            f"DIMENSION: {gap.get('primary_dimension')}\n"
            f"ORIGINATING PAPERS: {json.dumps(papers, ensure_ascii=False)}\n"
            f"DESCRIPTION:\n{gap.get('description')}\n\n"
            f"EXISTING EVIDENCE SUMMARY:\n{json.dumps(evidence_in[:8], ensure_ascii=False, indent=2)}\n\n"
            "Return one valid JSON object matching:\n"
            + json.dumps(schema, ensure_ascii=False, indent=2)
        )
        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=_LLMCritiqueOutput,
        )
        try:
            parsed = parse_json_response(raw.text)
            critique = _LLMCritiqueOutput.model_validate(parsed)
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse Mode A critique output: {exc}") from exc

        # Never treat internal critique alone as proven open novelty.
        limitations = list(
            dict.fromkeys(
                [
                    "Mode A performed internal LLM critical analysis only; external literature/web search was not run.",
                    "LLM reasoning alone cannot establish novelty or rule out newer solutions.",
                    *[f"Unsupported assumption: {item}" for item in critique.unsupported_assumptions],
                    *[f"Ambiguous wording: {item}" for item in critique.ambiguous_wording],
                    *critique.limitations,
                ]
            )
        )
        return {
            "verification_mode": "llm",
            "verification_status": "inconclusive"
            if critique.verification_status not in {"partially_addressed", "already_solved", "inconclusive"}
            else critique.verification_status,
            "novelty_verdict": "requires_further_verification",
            "summary": critique.summary,
            "supporting_count": 0,
            "contradicting_count": len(critique.possible_counterexamples),
            "potentially_solved_count": 0,
            "neutral_count": 0,
            "already_solved_papers": [],
            "verification_questions": critique.verification_questions,
            "competing_approaches": critique.possible_counterexamples,
            "alternative_explanations": critique.alternative_explanations,
            "recommended_revised_statement": critique.recommended_revised_statement,
            "confidence_explanation": critique.confidence_explanation
            or f"Scope assessment: {critique.scope_assessment}. External verification still required.",
            "outstanding_questions": critique.additional_evidence_needed,
            "evidence": [],
            "search_queries_used": [],
            "search_coverage_notes": [
                f"Scope assessment: {critique.scope_assessment}",
                "No external search executed in Mode A (LLM-only critique).",
            ],
            "limitations": limitations,
        }

    def _run_external_pipeline(
        self,
        gap: dict[str, Any],
        *,
        mode: str,
        owner_id: str,
        ownership_context: OwnershipContext | None,
        search_queries: list[str] | None = None,
        focus_contradictions: bool = True,
        max_literature_results: int = 6,
        max_web_results: int = 5,
        model: str | None = None,
    ) -> dict[str, Any]:
        base = self._base_service()
        queries = self._construct_queries(gap, search_queries, focus_contradictions=focus_contradictions)
        req = GapVerificationInput(
            project_id=str(gap["project_id"]),
            gap_id=str(gap.get("external_gap_key") or gap["id"]),
            gap_title=str(gap["title"]),
            gap_description=str(gap["description"]),
            domain_id=str(gap.get("primary_dimension") or "general"),
            source_gap_report_id=gap.get("source_gap_report_id"),
            search_queries=queries[:5],
            max_literature_results=max_literature_results,
            max_web_results=max_web_results,
            include_web_search=True,
        )
        candidates, queries_used, coverage_notes = base._gather_candidates(req)
        if not candidates:
            return {
                "verification_mode": mode,
                "verification_status": "inconclusive",
                "novelty_verdict": "insufficient_search_evidence",
                "summary": (
                    "Verification is inconclusive because external literature and web searches "
                    "returned zero verifiable sources. Zero results do not prove novelty."
                ),
                "supporting_count": 0,
                "contradicting_count": 0,
                "potentially_solved_count": 0,
                "neutral_count": 0,
                "already_solved_papers": [],
                "verification_questions": [
                    f"Which recent studies evaluate '{gap.get('title')}'?",
                    "Do newer methods already contradict or resolve this limitation?",
                ],
                "competing_approaches": [],
                "alternative_explanations": [],
                "recommended_revised_statement": None,
                "confidence_explanation": "No external sources returned; confidence cannot be elevated.",
                "outstanding_questions": [
                    "Broaden keywords or manually inspect recent domain proceedings.",
                ],
                "evidence": [],
                "search_queries_used": queries_used,
                "search_coverage_notes": coverage_notes,
                "limitations": [
                    "Zero external candidates retrieved.",
                    "Absence of retrieved evidence must not be interpreted as proof of novelty.",
                    *coverage_notes,
                ],
            }

        schema = _CombinedVerificationDraft.model_json_schema()
        prior_context = ""
        if mode == "combined":
            prior_context = (
                "ORIGINATING PAPER EVIDENCE:\n"
                + json.dumps((gap.get("evidence_summary") or [])[:6], ensure_ascii=False, indent=2)
                + "\nKNOWNS / ASSUMPTIONS:\n"
                + json.dumps(
                    {
                        "known_limitations": gap.get("known_limitations") or [],
                        "unresolved_assumptions": gap.get("unresolved_assumptions") or [],
                    },
                    ensure_ascii=False,
                )
                + "\n\nCritically compare originating evidence with external findings, identify competing "
                "approaches, alternative explanations, limitations, and recommend a refined gap statement if warranted.\n"
            )

        prompt = (
            f"You are verifying a research gap in mode '{mode}'.\n"
            "STRICT GROUNDING RULES:\n"
            "1. Use ONLY RETRIEVED CANDIDATE SOURCES below for evidence items; copy `source_title`, "
            "`source_identifier_or_url`, and `publication_date` verbatim without inventing DOIs, URLs, or dates.\n"
            "2. Distinguish publication_date from retrieval_date honestly (leave publication_date null if absent).\n"
            "3. Classify each evidence record honestly as `supporting`, `contradicting`, `potentially_solved`, or `neutral`.\n"
            "4. A lack of contradicting sources NEVER proves novelty; report inconclusive if evidence is weak.\n\n"
            f"GAP TITLE: {gap.get('title')}\n"
            f"GAP DESCRIPTION: {gap.get('description')}\n"
            f"{prior_context}\n"
            "RETRIEVED CANDIDATE SOURCES:\n"
            + json.dumps(candidates, ensure_ascii=False, indent=2)
            + "\n\nOUTPUT SCHEMA (one valid JSON object):\n"
            + json.dumps(schema, ensure_ascii=False, indent=2)
        )
        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=_CombinedVerificationDraft,
        )
        try:
            parsed = parse_json_response(raw.text)
            draft = _CombinedVerificationDraft.model_validate(parsed)
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse {mode} verification output: {exc}") from exc

        candidate_by_id = {c["source_identifier_or_url"].strip().lower(): c for c in candidates}
        candidate_by_title = {c["source_title"].strip().lower(): c for c in candidates}
        grounded: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        now_iso = utc_now_iso()

        for item in draft.evidence:
            matched = (
                candidate_by_id.get(item.source_identifier_or_url.strip().lower())
                or candidate_by_title.get(item.source_title.strip().lower())
            )
            if not matched:
                # Reject fabricated citations unconditionally
                continue
            dedup_id = matched["source_identifier_or_url"].strip().lower()
            if dedup_id in seen_urls:
                continue
            seen_urls.add(dedup_id)
            grounded.append(
                {
                    "source_title": matched["source_title"],
                    "source_identifier_or_url": matched["source_identifier_or_url"],
                    "publication_date": matched.get("publication_date"),
                    "retrieval_date": matched.get("retrieval_date") or now_iso,
                    "evidence_type": matched["evidence_type"],
                    "classification": item.classification,
                    "explanation": item.explanation,
                    "confidence": item.confidence,
                    "limitations": item.limitations,
                }
            )

        supporting_count = sum(1 for e in grounded if e["classification"] == "supporting")
        contradicting_count = sum(1 for e in grounded if e["classification"] == "contradicting")
        potentially_solved_count = sum(1 for e in grounded if e["classification"] == "potentially_solved")
        neutral_count = sum(1 for e in grounded if e["classification"] == "neutral")

        status = draft.verification_status
        verdict = draft.novelty_verdict
        limitations = list(dict.fromkeys([*draft.limitations, *coverage_notes]))
        if not grounded:
            status = "inconclusive"
            verdict = "insufficient_search_evidence"
            limitations.append("No candidate citations survived provenance matching against retrieved sources.")
        elif potentially_solved_count > 0 and status == "verified_open":
            status = "partially_addressed"
            verdict = "challenged_by_literature"

        already_solved = list(draft.already_solved_papers)
        for ev in grounded:
            if ev["classification"] == "potentially_solved" and ev["source_title"] not in already_solved:
                already_solved.append(ev["source_title"])

        return {
            "verification_mode": mode,
            "verification_status": status,
            "novelty_verdict": verdict,
            "summary": draft.summary,
            "supporting_count": supporting_count,
            "contradicting_count": contradicting_count,
            "potentially_solved_count": potentially_solved_count,
            "neutral_count": neutral_count,
            "already_solved_papers": already_solved,
            "verification_questions": draft.verification_questions,
            "competing_approaches": draft.competing_approaches,
            "alternative_explanations": draft.alternative_explanations,
            "recommended_revised_statement": draft.recommended_revised_statement,
            "confidence_explanation": draft.confidence_explanation,
            "outstanding_questions": draft.outstanding_questions,
            "evidence": grounded,
            "search_queries_used": queries_used,
            "search_coverage_notes": coverage_notes,
            "limitations": limitations,
        }

    def verify(
        self,
        gap: dict[str, Any],
        *,
        mode: str = "combined",
        owner_id: str,
        ownership_context: OwnershipContext | None = None,
        search_queries: list[str] | None = None,
        focus_contradictions: bool = True,
        max_literature_results: int = 6,
        max_web_results: int = 5,
        model: str | None = None,
    ) -> dict[str, Any]:
        if mode == "llm":
            return self.verify_mode_a_llm(gap, model=model)
        if mode in {"web", "combined"}:
            return self._run_external_pipeline(
                gap,
                mode=mode,
                owner_id=owner_id,
                ownership_context=ownership_context,
                search_queries=search_queries,
                focus_contradictions=focus_contradictions,
                max_literature_results=max_literature_results,
                max_web_results=max_web_results,
                model=model,
            )
        raise ResearchInputValidationError(f"Unsupported verification mode: '{mode}'. Use 'llm', 'web', or 'combined'.")
