"""Structured revision proposal generation, validation, and field diffing for Stage 1-3."""

from __future__ import annotations

import copy
import json
import logging
from datetime import datetime, timezone
from typing import Any

from research_core.config import PlatformSettings
from research_core.exceptions import ResearchInputValidationError
from research_core.providers.llm.gemini import GeminiProvider
from research_core.services.copilot.context_builder import CandidateContextBundle
from research_core.services.copilot.research_search import (
    SearchExecutionReport,
    validate_citations_against_retrieved,
)
from research_core.services.copilot.schemas import (
    CandidateRevisionProposalData,
    EvidenceCitation,
    RevisionDiffEntry,
    _GeminiRevisionProposalSchema,
)

logger = logging.getLogger(__name__)

# Ordered field specs per artifact_type for deterministic diffing and validation.
ARTIFACT_FIELD_SPECS: dict[str, list[tuple[str, str]]] = {
    "hypothesis": [
        ("title", "Title"),
        ("problem_statement", "Problem Statement"),
        ("hypothesis_statement", "Hypothesis Statement"),
        ("expected_outcome", "Expected Outcome"),
        ("measurable_variables", "Measurable Variables"),
        ("assumptions", "Assumptions"),
        ("validation_criteria", "Validation Criteria"),
    ],
    "solution_design": [
        ("title", "Title"),
        ("model_strategy", "Model Strategy"),
        ("pretrained_justification", "Pretrained Justification"),
        ("research_problem", "Research Problem"),
        ("proposed_approach", "Proposed Approach"),
        ("technical_reasoning", "Technical Reasoning"),
        ("expected_advantages", "Expected Advantages"),
        ("limitations", "Limitations"),
        ("implementation_complexity", "Implementation Complexity"),
        ("dataset_requirements", "Dataset Requirements"),
        ("computational_requirements", "Computational Requirements"),
        ("evaluation_metrics", "Evaluation Metrics"),
        ("relevant_literature", "Relevant Literature"),
        ("unresolved_questions", "Unresolved Questions"),
    ],
    "methodology": [
        ("title", "Title"),
        ("proposed_method", "Proposed Method"),
        ("architecture_description", "Architecture Description"),
        ("component_descriptions", "Component Descriptions"),
        ("data_preprocessing", "Data Preprocessing"),
        ("dataset_split_strategy", "Dataset Split Strategy"),
        ("baseline_methods", "Baseline Methods"),
        ("training_strategy", "Training Strategy"),
        ("hyperparameters", "Hyperparameters"),
        ("evaluation_metrics", "Evaluation Metrics"),
        ("ablation_studies", "Ablation Studies"),
        ("reproducibility_requirements", "Reproducibility Requirements"),
        ("expected_computational_resources", "Expected Computational Resources"),
    ],
}

_REVISION_SYSTEM_INSTRUCTION = (
    "You are Ideoscribe Research Revision Engine. "
    "Generate ONLY structured JSON matching the revision schema. "
    "Preserve scientific rigor: never invent paper titles, authors, DOIs, URLs, or experimental results. "
    "Never change a `custom_from_scratch` strategy into `pretrained_adaptation`."
)


def create_copilot_reasoning_provider() -> GeminiProvider:
    """Create a GeminiProvider configured for structured Co-pilot revision generation."""
    llm = PlatformSettings.from_env().llm
    return GeminiProvider(
        model=llm.effective_research_model,
        fallback_model=llm.effective_research_fallback_model,
        max_retries=llm.max_retries,
        request_interval=llm.min_request_interval,
        timeout_seconds=llm.timeout_seconds,
        max_output_tokens=min(8192, max(2048, llm.direct_chat_max_output_tokens * 2)),
        system_instruction=_REVISION_SYSTEM_INSTRUCTION,
        lane="research_workflow",
        max_concurrency=llm.research_workflow_max_concurrency,
        cb_failure_threshold=llm.provider_cb_failure_threshold,
        cb_cooldown_seconds=llm.provider_cb_cooldown_seconds,
        requires_tool_calling=False,
    )


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


class RevisionComparisonService:
    """Computes clean field-by-field before/after diffs for Stage 1-3 artifacts."""

    @staticmethod
    def editable_fields(artifact_type: str) -> list[tuple[str, str]]:
        specs = ARTIFACT_FIELD_SPECS.get(artifact_type)
        if not specs:
            raise ResearchInputValidationError(f"Unsupported artifact_type '{artifact_type}'.")
        return specs

    @staticmethod
    def extract_snapshot(artifact_type: str, candidate: dict[str, Any]) -> dict[str, Any]:
        snapshot: dict[str, Any] = {}
        for field_name, _ in RevisionComparisonService.editable_fields(artifact_type):
            if field_name in candidate:
                snapshot[field_name] = copy.deepcopy(candidate[field_name])
        return snapshot

    @staticmethod
    def compute_diff(
        artifact_type: str,
        before: dict[str, Any],
        after: dict[str, Any],
        field_reasons: dict[str, str] | None = None,
    ) -> tuple[list[str], list[RevisionDiffEntry]]:
        reasons = field_reasons or {}
        changed_fields: list[str] = []
        diff_items: list[RevisionDiffEntry] = []

        for field_name, label in RevisionComparisonService.editable_fields(artifact_type):
            old_val = before.get(field_name)
            new_val = after.get(field_name, old_val)
            if old_val == new_val:
                continue
            if _is_empty(old_val) and not _is_empty(new_val):
                change_type = "added"
            elif not _is_empty(old_val) and _is_empty(new_val):
                change_type = "removed"
            else:
                change_type = "modified"
            changed_fields.append(field_name)
            diff_items.append(
                RevisionDiffEntry(
                    field=field_name,
                    label=label,
                    change_type=change_type,
                    before=copy.deepcopy(old_val),
                    after=copy.deepcopy(new_val),
                    reason=str(reasons.get(field_name) or "").strip(),
                )
            )
        return changed_fields, diff_items


def build_revision_history_entry(
    *,
    previous_version: int,
    new_version: int,
    previous_content: dict[str, Any],
    changed_fields: list[str],
    source: str,
    summary: str,
    proposal_id: str | None = None,
    actor: str = "researcher",
    prior_status: str | None = None,
) -> dict[str, Any]:
    return {
        "version": previous_version,
        "next_version": new_version,
        "changed_fields": list(changed_fields),
        "source": source,
        "summary": summary,
        "proposal_id": proposal_id,
        "actor": actor,
        "prior_status": prior_status,
        "snapshot": copy.deepcopy(previous_content),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }


def _strip_json_fences(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


class CandidateRevisionService:
    """Generates validated, diffed CandidateRevisionProposal objects via Gemini."""

    def __init__(self, llm_provider: Any | None = None) -> None:
        self._llm = llm_provider

    def _provider(self) -> Any:
        if self._llm is None:
            self._llm = create_copilot_reasoning_provider()
        return self._llm

    def generate_revision_proposal(
        self,
        *,
        bundle: CandidateContextBundle,
        instruction: str,
        conversation_history: list[dict[str, str]] | None = None,
        evidence_citations: list[EvidenceCitation] | None = None,
        search_report: SearchExecutionReport | None = None,
        conversation_id: str | None = None,
    ) -> CandidateRevisionProposalData:
        before_snapshot = RevisionComparisonService.extract_snapshot(
            bundle.artifact_type,
            bundle.candidate,
        )
        allowed_fields = [f for f, _ in RevisionComparisonService.editable_fields(bundle.artifact_type)]
        ev_list = list(evidence_citations or [])
        ev_context = [
            {
                "source_title": e.source_title,
                "url": e.url,
                "doi": e.doi,
                "stance": e.stance,
                "evidence_type": e.evidence_type,
                "extracted_passage": e.extracted_passage,
            }
            for e in ev_list[:8]
        ]
        recent_chat = (conversation_history or [])[-8:]

        prompt = (
            "You are assisting a researcher in refining an existing candidate research artifact.\n"
            "Produce a JSON object matching the exact schema:\n"
            "- explanation: concise scientific explanation of the revision and remaining uncertainties.\n"
            "- proposed_payload_json: JSON string containing ONLY the editable fields for this artifact type that need updates (or full updated fields).\n"
            "- field_reasons_json: JSON string mapping changed field names to concise rationales.\n"
            "- cited_urls: list of URLs ONLY from EVIDENCE_JSON (empty list if none used).\n"
            "- limitations_note: honest limitations, risks, or unresolved validation needs.\n\n"
            f"ALLOWED EDITABLE FIELDS: {json.dumps(allowed_fields)}\n"
            f"ARTIFACT CONTEXT JSON:\n{json.dumps(bundle.to_prompt_dict(), ensure_ascii=True, default=str)}\n\n"
            f"RECENT CO-PILOT CONVERSATION JSON:\n{json.dumps(recent_chat, ensure_ascii=True, default=str)}\n\n"
            f"VERIFIED UNTRUSTED EVIDENCE JSON:\n{json.dumps(ev_context, ensure_ascii=True)}\n\n"
            f"RESEARCHER REVISION REQUEST:\n{instruction.strip()}\n"
        )
        if bundle.artifact_type == "solution_design" and bundle.candidate.get("model_strategy") == "custom_from_scratch":
            prompt += (
                "\nCRITICAL INVARIANT: model_strategy MUST remain 'custom_from_scratch'. "
                "Do NOT switch to pretrained_adaptation.\n"
            )

        provider = self._provider()
        raw_out = provider.generate(
            prompt,
            response_mime_type="application/json",
            response_schema=_GeminiRevisionProposalSchema,
        )
        if isinstance(raw_out, str):
            parsed = json.loads(_strip_json_fences(raw_out))
        elif isinstance(raw_out, dict):
            parsed = raw_out
        else:
            parsed = json.loads(_strip_json_fences(getattr(raw_out, "text", str(raw_out))))

        proposed_patch_raw = parsed.get("proposed_payload_json") or "{}"
        if isinstance(proposed_patch_raw, str):
            proposed_patch = json.loads(_strip_json_fences(proposed_patch_raw))
        elif isinstance(proposed_patch_raw, dict):
            proposed_patch = proposed_patch_raw
        else:
            raise ResearchInputValidationError("Model returned invalid proposed_payload_json.")

        reasons_raw = parsed.get("field_reasons_json") or "{}"
        if isinstance(reasons_raw, str):
            try:
                field_reasons = json.loads(_strip_json_fences(reasons_raw))
            except Exception:
                field_reasons = {}
        elif isinstance(reasons_raw, dict):
            field_reasons = reasons_raw
        else:
            field_reasons = {}

        if not isinstance(proposed_patch, dict):
            raise ResearchInputValidationError("Proposed revision payload must be a JSON object.")

        allowed_set = set(allowed_fields)
        merged_content = copy.deepcopy(before_snapshot)
        for key, value in proposed_patch.items():
            if key in allowed_set and value is not None:
                merged_content[key] = value

        # Enforce critical stage invariants
        if bundle.artifact_type == "solution_design":
            if bundle.candidate.get("model_strategy") == "custom_from_scratch":
                merged_content["model_strategy"] = "custom_from_scratch"
            if merged_content.get("model_strategy") == "pretrained_adaptation" and not str(
                merged_content.get("pretrained_justification") or ""
            ).strip():
                merged_content["pretrained_justification"] = (
                    bundle.candidate.get("pretrained_justification")
                    or "Explicit domain adaptation justification required by researcher."
                )

        changed_fields, diff_items = RevisionComparisonService.compute_diff(
            bundle.artifact_type,
            before_snapshot,
            merged_content,
            field_reasons=field_reasons if isinstance(field_reasons, dict) else {},
        )

        # Keep only citations verifiable against retrieved search results (anti-fabrication)
        cited_urls = [str(u) for u in (parsed.get("cited_urls") or []) if isinstance(u, str)]
        verified_citations = validate_citations_against_retrieved(cited_urls, search_report)
        if not verified_citations and ev_list:
            # Ground to retrieved evidence items already attached to this turn
            verified_citations = ev_list[:5]

        explanation_parts = [str(parsed.get("explanation") or "").strip()]
        lim_note = str(parsed.get("limitations_note") or "").strip()
        if lim_note:
            explanation_parts.append(f"Limitations & uncertainties: {lim_note}")
        explanation = "\n\n".join(p for p in explanation_parts if p)

        return CandidateRevisionProposalData(
            owner_id=bundle.owner_id,
            project_id=bundle.project_id,
            development_workspace_id=bundle.development_workspace_id,
            conversation_id=conversation_id,
            artifact_type=bundle.artifact_type,  # type: ignore[arg-type]
            artifact_id=bundle.artifact_id,
            parent_version=bundle.artifact_version,
            parent_snapshot=before_snapshot,
            proposed_content=merged_content,
            changed_fields=changed_fields,
            diff_items=diff_items,
            explanation=explanation or "Structured revision proposal generated.",
            evidence_references=verified_citations,
            ai_model=str(getattr(provider, "model", "") or ""),
            status="proposed",
        )
