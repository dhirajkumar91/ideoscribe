"""Hypothesis formulation, editing, and approval service."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from research_core.exceptions import (
    AnalysisParsingError,
    ResearchInputValidationError,
    validation_issues,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisCreateInput,
    HypothesisData,
    HypothesisUpdateInput,
    HypothesisVariable,
)
from research_core.utils.json_parser import parse_json_response
from research_core.utils.llm_output import as_list, as_text, first_value, pick_items

_VALID_VAR_ROLES = {"independent", "dependent", "control", "mediating", "other"}


class _GeminiHypothesisVariableSchema(BaseModel):
    """Compact branch-free variable schema for Gemini structured output."""

    name: str
    role: str
    metric: str
    description: str


class _GeminiHypothesisItemSchema(BaseModel):
    """Compact branch-free candidate hypothesis schema for Gemini structured output."""

    title: str
    problem_statement: str
    hypothesis_statement: str
    expected_outcome: str
    rationale: str
    research_question: str
    measurable_variables: list[_GeminiHypothesisVariableSchema]
    assumptions: list[str]
    validation_criteria: list[str]
    falsifiable_predictions: list[str]
    limitations: list[str]


class _GeminiHypothesisEnvelopeSchema(BaseModel):
    hypotheses: list[_GeminiHypothesisItemSchema] = Field(min_length=1, max_length=6)


def _normalize_var_role(raw_role: Any) -> str:
    cleaned = str(raw_role or "other").strip().lower()
    for candidate in ("independent", "dependent", "control", "mediating", "other"):
        if cleaned == candidate or cleaned.startswith(candidate):
            return candidate
    return "other"


def _normalize_variables(raw: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, HypothesisVariable):
            normalized.append(item.model_dump())
        elif isinstance(item, dict):
            name = as_text(first_value(item, "name", "variable", "label"))[:120]
            if not name:
                continue
            normalized.append(
                HypothesisVariable.model_validate(
                    {
                        "name": name,
                        "role": _normalize_var_role(item.get("role")),
                        "metric": as_text(item.get("metric"))[:300],
                        "description": as_text(item.get("description"))[:1000],
                    }
                ).model_dump()
            )
        elif isinstance(item, str) and item.strip():
            normalized.append(HypothesisVariable(name=item.strip()[:120]).model_dump())
    return normalized


class HypothesisService:
    """Create, generate, edit, and approve testable research hypotheses."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.provider = provider

    @staticmethod
    def _authorize_project(project_id: str, owner_id: str, ownership_context: OwnershipContext | None) -> None:
        if ownership_context is not None:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=project_id,
                    resource_type="project",
                    owner_id=owner_id,
                    project_id=project_id,
                ),
            )

    def create_hypothesis(
        self,
        payload: HypothesisCreateInput | dict[str, Any],
        *,
        owner_id: str,
        ownership_context: OwnershipContext | None = None,
    ) -> HypothesisData:
        try:
            data = (
                payload
                if isinstance(payload, HypothesisCreateInput)
                else HypothesisCreateInput.model_validate(payload)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid hypothesis payload", validation_errors=validation_issues(exc)) from exc

        self._authorize_project(data.project_id, owner_id, ownership_context)

        return HypothesisData(
            project_id=data.project_id,
            owner_id=owner_id,
            source_gap_id=data.source_gap_id,
            research_gap_id=data.research_gap_id,
            gap_version_id=data.gap_version_id,
            finalized_snapshot_id=data.finalized_snapshot_id,
            snapshot_digest=data.snapshot_digest,
            development_workspace_id=data.development_workspace_id,
            verification_report_id=data.verification_report_id,
            title=data.title.strip(),
            problem_statement=data.problem_statement.strip(),
            hypothesis_statement=data.hypothesis_statement.strip(),
            expected_outcome=data.expected_outcome.strip(),
            measurable_variables=_normalize_variables(data.measurable_variables),
            assumptions=[item.strip() for item in data.assumptions if item and item.strip()],
            validation_criteria=[item.strip() for item in data.validation_criteria if item and item.strip()],
            status=data.status,
        )

    def generate_hypotheses(
        self,
        *,
        project_id: str,
        owner_id: str,
        source_gap_id: str,
        gap_title: str,
        gap_description: str,
        verification_report: GapVerificationReportData | dict[str, Any] | None = None,
        snapshot_context: dict[str, Any] | None = None,
        count: int = 2,
        ownership_context: OwnershipContext | None = None,
        model: str | None = None,
    ) -> list[HypothesisData]:
        if self.provider is None:
            raise ResearchInputValidationError("LLMProvider is required to generate hypotheses.")
        self._authorize_project(project_id, owner_id, ownership_context)
        target_count = min(max(int(count), 1), 5)

        verification_payload = (
            verification_report.model_dump(mode="json")
            if isinstance(verification_report, GapVerificationReportData)
            else (verification_report or {})
        )
        snapshot_block = ""
        if snapshot_context:
            snapshot_block = (
                "\nAPPROVED IMMUTABLE SNAPSHOT CONTEXT:\n"
                + json.dumps(snapshot_context, ensure_ascii=False, default=str)[:4000]
                + "\n"
            )

        prompt = (
            "You are assisting a scientist in formulating falsifiable, testable research hypotheses "
            "grounded strictly in the approved immutable research gap snapshot.\n"
            f"Produce between 1 and {target_count} distinct hypotheses.\n"
            "Do NOT claim findings are proven; specify explicit measurable independent and dependent variables, "
            "rationale, falsifiable predictions, assumptions, limitations, and validation criteria.\n\n"
            f"GAP:\n- source_gap_id: {source_gap_id}\n- title: {gap_title}\n- description: {gap_description}\n"
            f"{snapshot_block}\n"
            "GAP VERIFICATION SUMMARY:\n"
            + json.dumps(verification_payload, ensure_ascii=False, default=str)[:4000]
            + "\n\nReturn a single JSON object with key `hypotheses` (list of objects having: "
            "`title`, `problem_statement`, `hypothesis_statement`, `expected_outcome`, `rationale`, `research_question`, "
            "`measurable_variables` (list of {name, role (independent|dependent|control|mediating|other), metric, description}), "
            "`assumptions` (list of strings), `validation_criteria` (non-empty list of strings), "
            "`falsifiable_predictions` (list of strings), `limitations` (list of strings))."
        )

        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=_GeminiHypothesisEnvelopeSchema,
        )
        try:
            items = pick_items(
                parse_json_response(raw.text),
                ("hypotheses", "candidates", "items"),
                required=("hypothesis_statement", "title"),
            )
        except AnalysisParsingError as exc:
            raise AnalysisParsingError(f"Failed to parse generated hypotheses: {exc}") from exc
        if not items:
            raise AnalysisParsingError("Generated hypotheses contained no candidates.")

        results: list[HypothesisData] = []
        skipped: list[str] = []
        verification_id = (
            verification_report.id
            if isinstance(verification_report, GapVerificationReportData)
            else (verification_payload.get("id") if isinstance(verification_payload, dict) else None)
        )
        for item in items[:target_count]:
            title_val = (as_text(item.get("title")) or gap_title).strip()[:300]
            problem_parts = [as_text(item.get("problem_statement")) or gap_description.strip()]
            rationale_val = as_text(item.get("rationale"))
            rq_val = as_text(item.get("research_question"))
            if rq_val:
                problem_parts.append(f"Research Question: {rq_val}")
            if rationale_val:
                problem_parts.append(f"Rationale: {rationale_val}")
            problem_val = "\n\n".join(p for p in problem_parts if p).strip()[:4000]

            predictions = as_list(item.get("falsifiable_predictions"))
            hyp_stmt = as_text(first_value(item, "hypothesis_statement", "hypothesis", "statement"))[:4000]
            exp_out = as_text(first_value(item, "expected_outcome", "expected_result", "expected_results"))[:4000]
            if not exp_out and predictions:
                exp_out = predictions[0][:4000]
            if not hyp_stmt or not exp_out:
                # No claim to test or no expected outcome: not a usable hypothesis.
                skipped.append(f"'{title_val}' has no hypothesis statement or expected outcome")
                continue

            assumptions = as_list(item.get("assumptions"))
            assumptions += [f"Limitation: {lim}" for lim in as_list(item.get("limitations"))]

            criteria = as_list(first_value(item, "validation_criteria", "success_criteria"))
            criteria += [f"Falsifiable prediction: {pred}" for pred in predictions]
            if not criteria:
                criteria = ["Empirical comparison and ablation against approved baseline"]

            variables = first_value(item, "measurable_variables", "variables") or []
            if isinstance(variables, (dict, str)):
                variables = [variables] if isinstance(variables, dict) else as_list(variables)

            try:
                results.append(
                    self.create_hypothesis(
                        {
                            "project_id": project_id,
                            "source_gap_id": source_gap_id,
                            "research_gap_id": snapshot_context.get("research_gap_id") if snapshot_context else None,
                            "gap_version_id": snapshot_context.get("gap_version_id") if snapshot_context else None,
                            "finalized_snapshot_id": snapshot_context.get("snapshot_id") if snapshot_context else None,
                            "snapshot_digest": snapshot_context.get("snapshot_digest") if snapshot_context else None,
                            "development_workspace_id": snapshot_context.get("development_workspace_id") if snapshot_context else None,
                            "verification_report_id": str(verification_id) if verification_id else None,
                            "title": title_val,
                            "problem_statement": problem_val,
                            "hypothesis_statement": hyp_stmt,
                            "expected_outcome": exp_out,
                            "measurable_variables": variables,
                            "assumptions": assumptions,
                            "validation_criteria": criteria,
                            "status": "proposed",
                        },
                        owner_id=owner_id,
                        ownership_context=ownership_context,
                    )
                )
            except ResearchInputValidationError as exc:
                # One malformed candidate must not discard the valid ones.
                skipped.append(str(exc))
        if not results:
            raise AnalysisParsingError(
                "None of the generated hypotheses were usable: " + "; ".join(skipped)[:500]
            )
        return results

    @staticmethod
    def apply_update(
        existing: HypothesisData,
        patch: HypothesisUpdateInput | dict[str, Any],
        *,
        ownership_context: OwnershipContext | None = None,
    ) -> HypothesisData:
        if ownership_context is not None:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=existing.id or existing.source_gap_id,
                    resource_type="project",
                    owner_id=existing.owner_id,
                    project_id=existing.project_id,
                ),
            )
        try:
            update = (
                patch
                if isinstance(patch, HypothesisUpdateInput)
                else HypothesisUpdateInput.model_validate(patch)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid hypothesis update", validation_errors=validation_issues(exc)) from exc

        payload = existing.model_dump()
        content_fields = (
            "title",
            "problem_statement",
            "hypothesis_statement",
            "expected_outcome",
            "assumptions",
            "validation_criteria",
        )
        changed_fields: list[str] = []
        for field in (
            *content_fields,
            "status",
            "review_notes",
        ):
            val = getattr(update, field)
            if val is not None:
                norm = val.strip() if isinstance(val, str) else val
                if field in content_fields and norm != payload.get(field):
                    changed_fields.append(field)
                payload[field] = norm
        if update.measurable_variables is not None:
            norm_vars = _normalize_variables(update.measurable_variables)
            if norm_vars != payload.get("measurable_variables"):
                changed_fields.append("measurable_variables")
            payload["measurable_variables"] = norm_vars
        if changed_fields:
            from research_core.services.copilot.revision_engine import (
                RevisionComparisonService,
                build_revision_history_entry,
            )

            prev_snapshot = RevisionComparisonService.extract_snapshot(
                "hypothesis", existing.model_dump()
            )
            new_version = int(existing.version or 1) + 1
            history = list(existing.version_history or [])
            history.append(
                build_revision_history_entry(
                    previous_version=int(existing.version or 1),
                    new_version=new_version,
                    previous_content=prev_snapshot,
                    changed_fields=changed_fields,
                    source="manual_edit",
                    summary=f"Manual update to {', '.join(changed_fields)}",
                    prior_status=existing.status,
                )
            )
            payload["version"] = new_version
            payload["version_history"] = history
            if update.status is None or existing.status == "approved":
                payload["status"] = "proposed"
        return HypothesisData.model_validate(payload)
