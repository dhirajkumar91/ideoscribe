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


class _GeneratedHypothesisList(BaseModel):
    hypotheses: list[dict[str, Any]] = Field(min_length=1, max_length=6)


def _normalize_variables(raw: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, HypothesisVariable):
            normalized.append(item.model_dump())
        elif isinstance(item, dict):
            normalized.append(HypothesisVariable.model_validate(item).model_dump())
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

        prompt = (
            "You are assisting a scientist in formulating falsifiable, testable research hypotheses "
            "grounded in a verified research gap.\n"
            f"Produce between 1 and {target_count} distinct hypotheses.\n"
            "Do NOT claim findings are proven; specify explicit measurable variables, assumptions, "
            "and validation criteria that can falsify or confirm each hypothesis.\n\n"
            f"GAP:\n- source_gap_id: {source_gap_id}\n- title: {gap_title}\n- description: {gap_description}\n\n"
            "GAP VERIFICATION SUMMARY:\n"
            + json.dumps(verification_payload, ensure_ascii=False, default=str)[:4000]
            + "\n\nReturn a single JSON object with key `hypotheses` (list of objects having: "
            "`title`, `problem_statement`, `hypothesis_statement`, `expected_outcome`, "
            "`measurable_variables` (list of {name, role, metric, description}), "
            "`assumptions` (list of strings), `validation_criteria` (non-empty list of strings))."
        )

        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.2,
            response_mime_type="application/json",
        )
        try:
            parsed = parse_json_response(raw.text)
            generated = _GeneratedHypothesisList.model_validate(parsed)
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse generated hypotheses: {exc}") from exc

        results: list[HypothesisData] = []
        verification_id = (
            verification_report.id
            if isinstance(verification_report, GapVerificationReportData)
            else (verification_payload.get("id") if isinstance(verification_payload, dict) else None)
        )
        for item in generated.hypotheses[:target_count]:
            results.append(
                self.create_hypothesis(
                    {
                        "project_id": project_id,
                        "source_gap_id": source_gap_id,
                        "verification_report_id": str(verification_id) if verification_id else None,
                        "title": item.get("title") or gap_title,
                        "problem_statement": item.get("problem_statement") or gap_description,
                        "hypothesis_statement": item.get("hypothesis_statement") or "",
                        "expected_outcome": item.get("expected_outcome") or "",
                        "measurable_variables": item.get("measurable_variables") or [],
                        "assumptions": item.get("assumptions") or [],
                        "validation_criteria": item.get("validation_criteria") or ["Empirical ablation comparison against baseline"],
                        "status": "proposed",
                    },
                    owner_id=owner_id,
                    ownership_context=ownership_context,
                )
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
        for field in (
            "title",
            "problem_statement",
            "hypothesis_statement",
            "expected_outcome",
            "assumptions",
            "validation_criteria",
            "status",
            "review_notes",
        ):
            val = getattr(update, field)
            if val is not None:
                payload[field] = val.strip() if isinstance(val, str) else val
        if update.measurable_variables is not None:
            payload["measurable_variables"] = _normalize_variables(update.measurable_variables)
        return HypothesisData.model_validate(payload)
