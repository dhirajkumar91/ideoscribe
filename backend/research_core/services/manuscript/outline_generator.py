"""Configurable, evidence-aware Manuscript Outline Generator."""

from __future__ import annotations

from typing import Any

from research_core.services.manuscript.schemas import ManuscriptType, OutlineSectionSpec

MANUSCRIPT_TEMPLATES: dict[ManuscriptType, list[tuple[str, str]]] = {
    "research_article": [
        ("abstract", "Abstract"),
        ("introduction", "1. Introduction"),
        ("related_work", "2. Related Work"),
        ("problem_statement", "3. Research Gap and Motivation"),
        ("research_objectives", "4. Research Objectives and Hypotheses"),
        ("contributions", "5. Proposed Solution and Contributions"),
        ("methodology", "6. Proposed Methodology"),
        ("experimental_setup", "7. Experimental Setup"),
        ("results", "8. Results"),
        ("statistical_analysis", "9. Statistical Analysis"),
        ("ablation_study", "10. Ablation Study"),
        ("robustness_analysis", "11. Robustness Analysis"),
        ("discussion", "12. Discussion"),
        ("limitations", "13. Limitations"),
        ("conclusion", "14. Conclusion"),
        ("references", "References"),
        ("appendices", "Appendices"),
    ],
    "conference_paper": [
        ("abstract", "Abstract"),
        ("introduction", "1. Introduction"),
        ("related_work", "2. Related Work"),
        ("methodology", "3. Methodology"),
        ("experimental_setup", "4. Experimental Setup"),
        ("results", "5. Experimental Results"),
        ("ablation_study", "6. Ablation Study"),
        ("limitations", "7. Limitations and Ethics"),
        ("conclusion", "8. Conclusion"),
        ("references", "References"),
    ],
    "review_article": [
        ("abstract", "Abstract"),
        ("introduction", "1. Introduction"),
        ("related_work", "2. Systematic Literature Synthesis"),
        ("problem_statement", "3. Verified Research Gaps and Contradictions"),
        ("discussion", "4. Comparative Discussion"),
        ("limitations", "5. Limitations of Current Literature"),
        ("conclusion", "6. Conclusion and Research Agenda"),
        ("references", "References"),
    ],
    "short_paper": [
        ("abstract", "Abstract"),
        ("introduction", "1. Introduction"),
        ("methodology", "2. Approach"),
        ("results", "3. Empirical Findings"),
        ("limitations", "4. Limitations"),
        ("conclusion", "5. Conclusion"),
        ("references", "References"),
    ],
    "technical_report": [
        ("abstract", "Executive Summary"),
        ("problem_statement", "1. Problem Definition"),
        ("methodology", "2. System and Model Design"),
        ("experimental_setup", "3. Environment and Dataset Specification"),
        ("results", "4. Evaluation Outcomes"),
        ("limitations", "5. Known Risks and Constraints"),
        ("appendices", "Appendix: Reproducibility Provenance"),
        ("references", "References"),
    ],
    "research_proposal": [
        ("abstract", "Abstract"),
        ("introduction", "1. Introduction"),
        ("related_work", "2. Related Work"),
        ("problem_statement", "3. Research Gap and Problem Statement"),
        ("research_objectives", "4. Research Questions and Hypotheses"),
        ("methodology", "5. Proposed Approach"),
        ("experimental_setup", "6. Experimental Design and Evaluation Plan"),
        ("expected_outcomes", "7. Expected Outcomes and Contributions"),
        ("limitations", "8. Limitations and Threats to Validity"),
        ("ethics_statement", "9. Ethical Considerations"),
        ("conclusion", "10. Conclusion and Future Work"),
        ("references", "References"),
    ],
    "thesis_chapter": [
        ("introduction", "1. Introduction"),
        ("related_work", "2. Background and Literature Review"),
        ("problem_statement", "3. Gap Identification and Research Questions"),
        ("methodology", "4. Proposed Framework and Architecture"),
        ("experimental_setup", "5. Experimental Protocol"),
        ("results", "6. Empirical Results"),
        ("statistical_analysis", "7. Statistical Validation"),
        ("ablation_study", "8. Component Ablation"),
        ("robustness_analysis", "9. Robustness Evaluation"),
        ("discussion", "10. Critical Discussion"),
        ("limitations", "11. Threats to Validity and Limitations"),
        ("conclusion", "12. Summary"),
        ("references", "References"),
    ],
}

ALWAYS_INCLUDED_BY_STRUCTURE = {"abstract", "introduction", "discussion", "limitations", "conclusion", "references"}


class OutlineGeneratorService:
    """Builds adaptive manuscript outlines supported by verified project evidence."""

    def generate_outline(
        self,
        *,
        manuscript_type: ManuscriptType,
        coverage: dict[str, Any],
        include_planned_sections: bool = False,
    ) -> list[OutlineSectionSpec]:
        template = MANUSCRIPT_TEMPLATES.get(manuscript_type, MANUSCRIPT_TEMPLATES["research_article"])
        cov_by_type = {item["section_type"]: item for item in coverage.get("section_coverage") or []}

        selected: list[OutlineSectionSpec] = []
        for sec_type, heading in template:
            cov = cov_by_type.get(sec_type) or {"readiness": "missing_evidence", "available_evidence_ids": []}
            readiness = cov.get("readiness") or "missing_evidence"
            # Do not force unbacked empirical sections when evidence is completely absent unless requested
            if (
                not include_planned_sections
                and sec_type not in ALWAYS_INCLUDED_BY_STRUCTURE
                and readiness == "missing_evidence"
            ):
                continue
            selected.append(
                OutlineSectionSpec(
                    section_type=sec_type,  # type: ignore[arg-type]
                    heading=heading,
                    evidence_references=list(cov.get("available_evidence_ids") or []),
                )
            )

        if not selected:
            selected = [
                OutlineSectionSpec(section_type="abstract", heading="Abstract", evidence_references=[]),
                OutlineSectionSpec(section_type="introduction", heading="1. Introduction", evidence_references=[]),
                OutlineSectionSpec(section_type="limitations", heading="2. Limitations", evidence_references=[]),
                OutlineSectionSpec(section_type="references", heading="References", evidence_references=[]),
            ]
        return selected
