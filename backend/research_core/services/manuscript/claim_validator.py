"""Claim and Scientific Integrity Validator for Phase 9 Manuscripts."""

from __future__ import annotations

import re
from typing import Any

from research_core.services.manuscript.citation_manager import extract_in_text_keys
from research_core.services.manuscript.schemas import ClaimType, ClaimValidationStatus

_NOVELTY_PATTERNS = re.compile(r"\b(novel|first ever|first time|unprecedented|state-of-the-art|sota)\b", re.IGNORECASE)
_STAT_PATTERNS = re.compile(
    r"\b(statistically significant|significance level|p\s*[<≤]\s*0\.\d+|p-value|confidence interval|cohen'?s d|wilcoxon|paired t-test)\b",
    re.IGNORECASE,
)
_CAUSAL_PATTERNS = re.compile(r"\b(proves?|causes?|caused by|conclusively demonstrates?)\b", re.IGNORECASE)
_TEST_SPLIT_PATTERNS = re.compile(r"\b(test set|test split|held-out test|final test evaluation)\b", re.IGNORECASE)
_RESULT_NUM_PATTERNS = re.compile(
    r"\b(accuracy|f1|wer|cer|bleu|rouge|mae|rmse|r2)\s*(?:=|of|is|was|:)?\s*([0-9]+(?:\.[0-9]+)?)\b",
    re.IGNORECASE,
)
_HYPOTHESIS_AS_FACT_PATTERNS = re.compile(r"\b(will improve|guarantees?|always improves?)\b", re.IGNORECASE)


def _split_sentences(text: str) -> list[str]:
    if not text or not text.strip():
        return []
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#") and not ln.strip().startswith("|")]
    sentences: list[str] = []
    for ln in raw_lines:
        if ln.startswith("- "):
            ln = ln[2:].strip()
        for part in re.split(r"(?<=[.!?])\s+", ln):
            clean = part.strip()
            if len(clean) >= 20:
                sentences.append(clean)
    return sentences


def _classify_claim_type(section_type: str, sentence: str) -> ClaimType:
    if _STAT_PATTERNS.search(sentence) or section_type == "statistical_analysis":
        return "statistical_claim"
    if section_type == "related_work":
        return "literature_claim"
    if section_type == "limitations":
        return "limitation_claim"
    if section_type in {"contributions"} or _NOVELTY_PATTERNS.search(sentence):
        return "contribution_claim"
    if section_type == "methodology":
        return "methodology_claim"
    if section_type == "experimental_setup":
        return "implementation_claim"
    if section_type in {"results", "ablation_study", "robustness_analysis", "discussion", "conclusion"}:
        return "experimental_claim"
    return "experimental_claim"


class ClaimValidatorService:
    """Links manuscript sentences/claims to verified evidence and detects scientific integrity issues."""

    def validate_manuscript(
        self,
        *,
        owner_id: str,
        manuscript: dict[str, Any],
        sections: list[dict[str, Any]],
        evidence_records: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        repo: Any,
    ) -> dict[str, Any]:
        ev_by_id = {e["evidence_id"]: e for e in evidence_records}
        ev_by_cat: dict[str, list[dict[str, Any]]] = {}
        for e in evidence_records:
            ev_by_cat.setdefault(e["evidence_type"], []).append(e)

        citation_keys = {c["citation_key"] for c in citations}
        eval_metrics_map: dict[str, list[float]] = {}
        has_final_test_eval = False
        for e in ev_by_cat.get("evaluation", []):
            raw_ev = e.get("raw_value_reference") or {}
            if raw_ev.get("is_final_test_evaluation"):
                has_final_test_eval = True
            for m in raw_ev.get("metrics") or []:
                name = str(m.get("metric_name") or "").lower()
                eval_metrics_map.setdefault(name, []).append(float(m["metric_value"]))

        gap_verified_unsolved = any(
            (e.get("raw_value_reference") or {}).get("verification_status") == "verified"
            and int((e.get("raw_value_reference") or {}).get("potentially_solved_count") or 0) == 0
            for e in ev_by_cat.get("research_gap", [])
            if e["evidence_id"].startswith("gapv:")
        )
        has_conflicting_gap = any(e.get("verification_status") == "conflicting" for e in ev_by_cat.get("research_gap", []))
        has_stats = len(ev_by_cat.get("statistical", [])) > 0
        has_ablation = len(ev_by_cat.get("ablation", [])) > 0

        claim_rows: list[dict[str, Any]] = []
        status_counts: dict[str, int] = {
            "supported": 0,
            "partially_supported": 0,
            "unsupported": 0,
            "conflicting_evidence": 0,
            "requires_researcher_review": 0,
        }

        for sec in sections:
            sec_type = sec["section_type"]
            sec_ev_ids = [eid for eid in (sec.get("evidence_references") or []) if eid in ev_by_id]
            for sentence in _split_sentences(sec.get("content") or ""):
                # Skip explicit missing placeholders
                if "[MISSING:" in sentence or "[PROVISIONAL" in sentence:
                    continue
                ctype = _classify_claim_type(sec_type, sentence)
                issues: list[str] = []
                linked_ev = list(sec_ev_ids)

                # 1. Check unresolved citations inside the claim
                for ck in extract_in_text_keys(sentence):
                    if ck not in citation_keys:
                        issues.append(f"Unresolved citation key '[{ck}]' in claim.")

                # 2. Check novelty claims
                if _NOVELTY_PATTERNS.search(sentence) and not gap_verified_unsolved:
                    issues.append(
                        "Novelty or SOTA claim lacks verified gap report confirming zero already-solved prior papers."
                    )

                # 3. Check statistical significance assertions
                if _STAT_PATTERNS.search(sentence) and not has_stats:
                    issues.append(
                        "Statistical significance or interval claim lacks an underlying StatisticalAnalysisReport."
                    )

                # 4. Check causal overstatement
                if _CAUSAL_PATTERNS.search(sentence) and not (has_ablation and has_stats):
                    issues.append(
                        "Causal claim requires controlled ablation AND statistical evidence; rephrase cautiously."
                    )

                # 5. Check test-split provenance
                if _TEST_SPLIT_PATTERNS.search(sentence) and not has_final_test_eval:
                    issues.append(
                        "Claim references test-split performance without an evaluation record marked is_final_test_evaluation=True."
                    )

                # 6. Check hypotheses stated as established facts
                if _HYPOTHESIS_AS_FACT_PATTERNS.search(sentence):
                    issues.append("Claim states an unverified hypothesis as a guaranteed finding.")

                # 7. Check numerical accuracy vs recorded evaluation metrics
                for m_match in _RESULT_NUM_PATTERNS.finditer(sentence):
                    m_name = m_match.group(1).lower()
                    claimed_val = float(m_match.group(2))
                    recorded = eval_metrics_map.get(m_name)
                    if not recorded:
                        issues.append(
                            f"Numerical metric '{m_name}={claimed_val}' has no matching verified ModelEvaluation record."
                        )
                    elif not any(abs(claimed_val - rv) <= 0.005 for rv in recorded):
                        issues.append(
                            f"Numerical discrepancy: '{m_name}={claimed_val}' does not match recorded evaluation values {recorded}."
                        )

                # 8. Experimental / limitation / methodology grounding check
                if ctype == "experimental_claim" and not ev_by_cat.get("evaluation"):
                    issues.append("Experimental claim made when zero verified ModelEvaluation records exist.")
                if ctype == "literature_claim" and not (ev_by_cat.get("literature") or extract_in_text_keys(sentence)):
                    issues.append("Literature claim lacks paper citation or retrieved literature evidence.")

                # Determine status honestly
                v_status: ClaimValidationStatus
                if any("conflicting" in i.lower() for i in issues) or (ctype in {"contribution_claim", "literature_claim"} and has_conflicting_gap and _NOVELTY_PATTERNS.search(sentence)):
                    v_status = "conflicting_evidence"
                    if has_conflicting_gap:
                        issues.append("Conflicting literature or gap-verification evidence exists for this topic.")
                elif any(
                    msg in issue
                    for issue in issues
                    for msg in (
                        "Numerical discrepancy",
                        "no matching verified ModelEvaluation",
                        "zero verified ModelEvaluation",
                        "Statistical significance",
                        "without an evaluation record marked is_final_test_evaluation",
                        "Unresolved citation key",
                    )
                ):
                    v_status = "unsupported"
                elif issues:
                    v_status = "requires_researcher_review"
                elif not linked_ev:
                    v_status = "partially_supported"
                    issues.append("No direct section-level evidence reference attached; link evidence or review manually.")
                else:
                    v_status = "supported"

                status_counts[v_status] = status_counts.get(v_status, 0) + 1
                conf = "verified_evidence" if v_status == "supported" else (
                    "conflicting" if v_status == "conflicting_evidence" else "needs_review"
                )
                claim_rows.append(
                    {
                        "section_id": sec["section_id"],
                        "claim_text": sentence,
                        "claim_type": ctype,
                        "evidence_references": linked_ev,
                        "validation_status": v_status,
                        "confidence_or_support_level": conf,
                        "explanation": "; ".join(issues) if issues else "Backed by linked project evidence and verified records.",
                        "issues": issues,
                        "reviewer_status": "pending",
                    }
                )

        saved = repo.replace_manuscript_claims(owner_id, manuscript["id"], claim_rows)
        total = len(saved)
        traceable = sum(1 for c in saved if c["validation_status"] in {"supported", "partially_supported"})
        return {
            "manuscript_id": manuscript["id"],
            "total_claims": total,
            "status_counts": status_counts,
            "source_traceability_score": round(traceable / total, 4) if total else 1.0,
            "validation_scope_note": (
                "Performs source-traceability, numerical consistency, statistical-provenance, and citation completeness "
                "checks; does not perform external plagiarism detection."
            ),
            "claims": saved,
        }
