"""Unit & service tests for Phase 9 Research Manuscript Generation & Scientific Writing."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from adapters.storage.local_stores import LocalExperimentArtifactStore
from database.models.analysis_report import AnalysisReport
from database.models.evaluation import (
    EvaluationMetricResult,
    ModelEvaluation,
    StatisticalAnalysisReport,
)
from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.manuscript import (
    ManuscriptArtifact,
    ManuscriptCitation,
    ManuscriptClaim,
    ManuscriptExport,
    ManuscriptSection,
    ManuscriptVersion,
    ResearchManuscript,
)
from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import ExecutionArtifact, ExecutionJob
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.manuscript import ManuscriptRegistry, UnsupportedExportCapabilityError
from research_core.services.manuscript.citation_manager import format_citation_entry
from research_core.services.manuscript.schemas import (
    CitationValidateInput,
    FigureGenerateInput,
    ManuscriptCreateInput,
    ManuscriptExportInput,
    ManuscriptReviewActionInput,
    OutlineGenerateInput,
    SectionGenerateInput,
    SectionPatchInput,
    SectionRewriteInput,
    TableGenerateInput,
)
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


class _MockLLM(LLMProvider):
    def __init__(self, text: str) -> None:
        self._text = text
        self.prompts: list[str] = []

    def generate(self, prompt, **kwargs) -> LLMResponse:
        self.prompts.append(str(prompt))
        return LLMResponse(text=self._text, model="mock-model", provider="mock-provider")


def _sqlite_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn: Any, _rec: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    for tbl in (
        ResearchProject.__table__,
        AnalysisReport.__table__,
        GapVerificationReport.__table__,
        GapEvidence.__table__,
        ResearchHypothesis.__table__,
        SolutionDesign.__table__,
        ResearchMethodology.__table__,
        ResearchEnvironment.__table__,
        ResearchDataset.__table__,
        DatasetVersion.__table__,
        DatasetSplit.__table__,
        ModelDesign.__table__,
        ModelArchitectureVersion.__table__,
        ResearchCodeProject.__table__,
        CodeGenerationVersion.__table__,
        ExecutionJob.__table__,
        ExecutionArtifact.__table__,
        ResearchExperiment.__table__,
        ExperimentConfigVersion.__table__,
        ExperimentRun.__table__,
        ModelEvaluation.__table__,
        EvaluationMetricResult.__table__,
        StatisticalAnalysisReport.__table__,
        ResearchManuscript.__table__,
        ManuscriptVersion.__table__,
        ManuscriptSection.__table__,
        ManuscriptClaim.__table__,
        ManuscriptCitation.__table__,
        ManuscriptArtifact.__table__,
        ManuscriptExport.__table__,
    ):
        tbl.create(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _seed_project(factory, tmp_path: Path, *, owner_id: str = "user-a", with_eval: bool = True) -> dict[str, Any]:
    with factory() as s:
        with s.begin():
            proj = ResearchProject(owner_id=owner_id, external_id=f"ext-{uuid4().hex[:6]}", name="Dysarthria ASR Study")
            s.add(proj)
            s.flush()
            gv = GapVerificationReport(
                project_id=proj.id,
                owner_id=owner_id,
                gap_id="gap-1",
                gap_title="Phase invariance under severe dysarthria",
                gap_description="Standard MFCC features degrade under irregular articulation.",
                verification_status="verified",
                novelty_verdict="partially_addressed",
                summary="Mixed evidence",
                supporting_count=1,
                contradicting_count=1,
                potentially_solved_count=1,
            )
            s.add(gv)
            s.flush()
            s.add(
                GapEvidence(
                    verification_report_id=gv.id,
                    project_id=proj.id,
                    owner_id=owner_id,
                    source_title="Prior Wavelet ASR Paper",
                    source_identifier_or_url="10.1000/prior",
                    retrieval_date="2026-12-16",
                    evidence_type="paper",
                    classification="contradicting",
                    explanation="Reported partial gains on mild dysarthria.",
                    confidence="high",
                    limitations="Small sample",
                )
            )
            hyp = ResearchHypothesis(
                project_id=proj.id,
                owner_id=owner_id,
                source_gap_id="gap-1",
                title="DSS reduces WER variance",
                problem_statement="MFCC loses temporal modulation fidelity",
                hypothesis_statement="Deep Scattering Spectrum reduces WER on validation split",
                expected_outcome="Lower WER variance",
                measurable_variables=["wer"],
                assumptions=["Clean mic recording"],
                validation_criteria=["validation wer <= 0.15"],
                status="approved",
            )
            s.add(hyp)
            s.flush()
            sol = SolutionDesign(
                project_id=proj.id,
                owner_id=owner_id,
                hypothesis_id=hyp.id,
                title="DSS Frontend",
                model_strategy="custom_from_scratch",
                research_problem="Acoustic invariance",
                proposed_approach="Custom 2-layer scattering transform + conformer",
                technical_reasoning="Translation invariance",
                status="approved",
            )
            s.add(sol)
            s.flush()
            meth = ResearchMethodology(
                project_id=proj.id,
                owner_id=owner_id,
                solution_design_id=sol.id,
                version=1,
                title="DSS Protocol",
                architecture_description="Scattering + Conformer encoder",
                proposed_method="Custom scattering encoder trained with CTC",
                data_preprocessing=["16kHz mono normalization"],
                dataset_split_strategy="Speaker-disjoint",
                training_strategy="AdamW lr=0.001",
                hyperparameters={"learning_rate": 0.001},
                evaluation_metrics=["wer"],
            )
            s.add(meth)
            s.flush()
            ds = ResearchDataset(owner_id=owner_id, project_id=proj.id, name="TORGO", domain_id="speech", format_name="wav")
            s.add(ds)
            s.flush()
            dv = DatasetVersion(
                owner_id=owner_id, project_id=proj.id, dataset_id=ds.id, version_number=1, storage_uri="local://ds/1", relative_path="1", filename="ds.csv", sha256="dsha123", size_bytes=120, manifest={}, is_locked=True
            )
            s.add(dv)
            s.flush()
            sp = DatasetSplit(
                owner_id=owner_id, project_id=proj.id, dataset_id=ds.id, version_id=dv.id, name="spk-group", strategy="group", split_ratios={"train": 0.8, "validation": 0.2}, random_seed=42, status="approved"
            )
            s.add(sp)
            s.flush()

            if with_eval:
                env = ResearchEnvironment(
                    owner_id=owner_id, project_id=proj.id, environment_name="cpu-env", operating_system="Windows", python_executable="python", python_version="3.13", framework="pytorch", framework_version="2.4", compute_provider="local", device_type="cpu", validation_status="valid"
                )
                s.add(env)
                s.flush()
                md = ModelDesign(
                    owner_id=owner_id, project_id=proj.id, hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, dataset_version_id=dv.id, model_name="DSS-Net", strategy="custom_from_scratch", framework="pytorch", architecture_spec={}, review_status="approved"
                )
                s.add(md)
                s.flush()
                mav = ModelArchitectureVersion(
                    owner_id=owner_id, project_id=proj.id, model_design_id=md.id, version_number=1, strategy="custom_from_scratch", framework="pytorch", architecture_spec={"components": [{"name": "scattering"}]}, review_status="approved", is_locked=True
                )
                s.add(mav)
                s.flush()
                cp = ResearchCodeProject(
                    owner_id=owner_id, project_id=proj.id, model_design_id=md.id, architecture_version_id=mav.id, dataset_version_id=dv.id, methodology_id=meth.id, name="dss_code", framework="pytorch", storage_uri="local://code/1", current_version_number=1, validation_status="valid", validation_report={"valid": True, "errors": []}, review_status="approved"
                )
                s.add(cp)
                s.flush()
                cv = CodeGenerationVersion(
                    owner_id=owner_id, project_id=proj.id, code_project_id=cp.id, version_number=1, status="approved", is_approved=True, manifest={"manifest_sha256": "csha"}, files_snapshot={"train.py": "print(1)"}, validation_report={"valid": True, "errors": []}, change_summary="v1"
                )
                s.add(cv)
                s.flush()
                job_ok = ExecutionJob(
                    owner_id=owner_id,
                    project_id=proj.id,
                    code_project_id=cp.id,
                    code_generation_version_id=cv.id,
                    architecture_version_id=mav.id,
                    dataset_version_id=dv.id,
                    dataset_split_id=sp.id,
                    environment_id=env.id,
                    methodology_id=meth.id,
                    framework="pytorch",
                    status="succeeded",
                    execution_config={"environment_id": str(env.id), "dataset_split_id": str(sp.id), "random_seed": 42},
                    resource_policy={"cpu_cores": 2.0},
                )
                job_fail = ExecutionJob(
                    owner_id=owner_id,
                    project_id=proj.id,
                    code_project_id=cp.id,
                    code_generation_version_id=cv.id,
                    architecture_version_id=mav.id,
                    dataset_version_id=dv.id,
                    dataset_split_id=sp.id,
                    environment_id=env.id,
                    methodology_id=meth.id,
                    framework="pytorch",
                    status="failed",
                    execution_config={"environment_id": str(env.id), "dataset_split_id": str(sp.id)},
                    resource_policy={"cpu_cores": 2.0},
                )
                s.add_all([job_ok, job_fail])
                s.flush()
                exp = ResearchExperiment(
                    owner_id=owner_id, project_id=proj.id, name="EXP-DSS", research_objective="Measure DSS WER", hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, model_design_id=md.id, dataset_version_id=dv.id, dataset_split_id=sp.id, environment_id=env.id, framework="pytorch", status="completed"
                )
                s.add(exp)
                s.flush()
                cfg = ExperimentConfigVersion(
                    owner_id=owner_id,
                    project_id=proj.id,
                    experiment_id=exp.id,
                    version_number=1,
                    configuration_json={"lr": 0.001},
                    config_sha256="cfgsha" + ("0" * 58),
                    change_summary="init",
                    architecture_version_id=mav.id,
                    code_generation_version_id=cv.id,
                    dataset_version_id=dv.id,
                    dataset_split_id=sp.id,
                    environment_id=env.id,
                    methodology_version=1,
                )
                s.add(cfg)
                s.flush()
                run_ok = ExperimentRun(
                    owner_id=owner_id,
                    project_id=proj.id,
                    experiment_id=exp.id,
                    config_version_id=cfg.id,
                    execution_job_id=job_ok.id,
                    run_number=1,
                    code_generation_version_id=cv.id,
                    architecture_version_id=mav.id,
                    dataset_version_id=dv.id,
                    dataset_split_id=sp.id,
                    environment_id=env.id,
                    status="succeeded",
                    execution_config=job_ok.execution_config,
                )
                run_fail = ExperimentRun(
                    owner_id=owner_id,
                    project_id=proj.id,
                    experiment_id=exp.id,
                    config_version_id=cfg.id,
                    execution_job_id=job_fail.id,
                    run_number=2,
                    code_generation_version_id=cv.id,
                    architecture_version_id=mav.id,
                    dataset_version_id=dv.id,
                    dataset_split_id=sp.id,
                    environment_id=env.id,
                    status="failed",
                    notes="OOM on batch=128",
                    execution_config=job_fail.execution_config,
                )
                s.add_all([run_ok, run_fail])
                s.flush()
                ev = ModelEvaluation(
                    owner_id=owner_id, project_id=proj.id, experiment_id=exp.id, run_id=run_ok.id, execution_job_id=job_ok.id, code_generation_version_id=cv.id, architecture_version_id=mav.id, dataset_version_id=dv.id, dataset_split_id=sp.id, split_name="validation", task_type="speech_recognition", domain_id="speech", is_final_test_evaluation=False, sample_count=10, verification_status="verified"
                )
                s.add(ev)
                s.flush()
                s.add(
                    EvaluationMetricResult(
                        evaluation_id=ev.id, owner_id=owner_id, metric_name="wer", metric_value=0.125, unit="rate", definition_version="speech.wer.v1", higher_is_better=False, sample_count=10, details={}
                    )
                )
            store = LocalExperimentArtifactStore(tmp_path / "artifacts")
            return {"project_id": str(proj.id), "store": store}


def test_evidence_aggregation_coverage_ownership_and_provisional_outline(tmp_path: Path) -> None:
    factory = _sqlite_factory()
    seeded_no_eval = _seed_project(factory, tmp_path, owner_id="user-a", with_eval=False)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo, artifact_store=seeded_no_eval["store"])

    # Ownership check rejects different owner
    with pytest.raises(AnalysisNotFoundError):
        reg.evidence.aggregate_project_evidence(owner_id="user-b", project_id=seeded_no_eval["project_id"])

    agg = reg.evidence.aggregate_project_evidence(owner_id="user-a", project_id=seeded_no_eval["project_id"])
    cov = agg["coverage"]
    assert cov["conflicting_records"] >= 1
    assert "evaluation" in cov["categories_missing"]

    # Adaptive outline omits empirical results when evaluations don't exist
    ms = reg.create_manuscript(
        owner_id="user-a",
        project_id=seeded_no_eval["project_id"],
        payload=ManuscriptCreateInput(title="Provisional DSS Study", manuscript_type="research_article"),
    )
    sections = reg.generate_outline("user-a", ms["id"], OutlineGenerateInput(include_planned_sections=False))
    sec_types = [s["section_type"] for s in sections]
    assert "results" not in sec_types
    assert "abstract" in sec_types

    # Abstract without experiments produces clearly marked provisional abstract without fake numbers
    abs_sec = next(s for s in sections if s["section_type"] == "abstract")
    drafted = reg.generate_section("user-a", ms["id"], abs_sec["section_id"], SectionGenerateInput())
    assert "PROVISIONAL ABSTRACT" in drafted["content"]


def test_citation_styles_duplicates_validation_and_claim_integrity(tmp_path: Path) -> None:
    factory = _sqlite_factory()
    seeded = _seed_project(factory, tmp_path, owner_id="user-a", with_eval=True)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo, artifact_store=seeded["store"])

    # Verify formatting styles never invent missing fields
    meta = {"title": "Audio Scattering Study", "authors": ["Alice Smith", "Bob Jones"], "year": "2025", "venue": "ICASSP"}
    for style in ("IEEE", "APA 7", "ACM", "Chicago", "Vancouver"):
        formatted = format_citation_entry(meta=meta, style=style, number=1, doi="10.1109/x")  # type: ignore[arg-type]
        assert "Audio Scattering Study" in formatted

    ms = reg.create_manuscript(
        owner_id="user-a",
        project_id=seeded["project_id"],
        payload=ManuscriptCreateInput(title="DSS Empirical Validation", citation_style="IEEE"),
    )
    # Seed two citations including missing metadata + duplicate DOI check
    repo.upsert_citations(
        "user-a",
        ms["id"],
        [
            {
                "paper_id": "p1",
                "citation_key": "smith2025dss",
                "citation_style": "IEEE",
                "bibliographic_metadata": {"title": "DSS Paper", "authors": ["A. Smith"], "year": "2025"},
                "doi": "10.1000/dup",
                "verification_status": "metadata_exists",
                "missing_fields": ["venue"],
                "reference_number": 1,
            },
            {
                "paper_id": "p2",
                "citation_key": "doe2025dup",
                "citation_style": "IEEE",
                "bibliographic_metadata": {"title": "Dup DOI Paper", "authors": []},
                "doi": "10.1000/dup",
                "verification_status": "incomplete_metadata",
                "missing_fields": ["authors", "year", "venue"],
                "reference_number": 2,
            },
        ],
    )
    sections = reg.generate_outline("user-a", ms["id"], OutlineGenerateInput(include_planned_sections=False))
    res_sec = next(s for s in sections if s["section_type"] == "results")

    # Researcher injects claims with: numerical discrepancy, test-split claim without final test eval, stat significance without stat report, unresolved cite
    reg.patch_section(
        "user-a",
        ms["id"],
        res_sec["section_id"],
        SectionPatchInput(
            content=(
                "Our model achieved wer=0.010 on the held-out test set, which is a novel breakthrough and "
                "statistically significant at p < 0.05 according to [missing_ref_2026]. We cite [smith2025dss]."
            )
        ),
    )

    cite_val = reg.validate_citations(
        "user-a",
        ms["id"],
        CitationValidateInput(verified_dois={"10.1000/dup": True}, inspected_paper_ids=["p1"]),
    )
    assert "missing_ref_2026" in cite_val["unresolved_keys"]
    assert "doe2025dup" in cite_val["uncited_keys"]
    assert len(cite_val["duplicates"]) >= 1
    p1_cite = next(c for c in cite_val["citations"] if c["citation_key"] == "smith2025dss")
    # p1 inspected -> content_inspected (distinct from DOI-only)
    assert p1_cite["verification_status"] == "content_inspected"

    claim_res = reg.validate_claims("user-a", ms["id"])
    assert claim_res["status_counts"]["unsupported"] >= 1
    flagged = next(c for c in claim_res["claims"] if "wer=0.010" in c["claim_text"])
    assert flagged["validation_status"] == "unsupported"
    assert "Numerical discrepancy" in flagged["explanation"]
    assert "does not perform external plagiarism detection" in claim_res["validation_scope_note"]

    # Approval MUST block while unsupported claims remain
    with pytest.raises(ResearchInputValidationError, match="unsupported or conflicting"):
        reg.approve_manuscript("user-a", ms["id"], ManuscriptReviewActionInput())


def test_versioning_diff_restore_figures_tables_review_and_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = _sqlite_factory()
    seeded = _seed_project(factory, tmp_path, owner_id="user-a", with_eval=True)
    repo = PostgresManuscriptRepository(session_factory=factory)
    llm = _MockLLM("Measured validation split WER is 0.125 across 10 samples.")
    reg = ManuscriptRegistry(repo, llm_provider=llm, artifact_store=seeded["store"])

    ms = reg.create_manuscript(
        owner_id="user-a",
        project_id=seeded["project_id"],
        payload=ManuscriptCreateInput(title="DSS Complete Evaluation", target_venue="IEEE TASLP", citation_style="IEEE"),
    )
    sections = reg.generate_outline("user-a", ms["id"], OutlineGenerateInput(include_planned_sections=False))
    res_sec = next(s for s in sections if s["section_type"] == "results")

    # Researcher writes custom text; AI rewrite proposes suggestion without overwriting researcher text!
    reg.patch_section(
        "user-a",
        ms["id"],
        res_sec["section_id"],
        SectionPatchInput(content="Measured validation split wer=0.125 across ten speakers."),
    )
    suggested = reg.rewrite_section(
        "user-a",
        ms["id"],
        res_sec["section_id"],
        SectionRewriteInput(mode="concise", save_as_suggestion=True),
    )
    assert suggested["pending_suggestion"] is not None
    assert suggested["content"] == "Measured validation split wer=0.125 across ten speakers."

    # Accepting replacement on researcher text without confirmation must fail
    with pytest.raises(ResearchInputValidationError, match="confirm_replace_researcher_text"):
        reg.patch_section("user-a", ms["id"], res_sec["section_id"], SectionPatchInput(suggestion_action="accept"))

    # Snapshot v1 -> update -> Snapshot v2 -> compare diff -> restore v1 as v3
    v1 = reg.versioning.create_snapshot(
        owner_id="user-a",
        manuscript=reg.repo.get_manuscript("user-a", ms["id"]),  # type: ignore[arg-type]
        sections=reg.repo.list_sections("user-a", ms["id"]),
        citations=[],
        artifacts=[],
        change_summary="Initial researcher draft",
        created_by="user-a",
    )
    reg.patch_section(
        "user-a",
        ms["id"],
        res_sec["section_id"],
        SectionPatchInput(content="Measured validation wer=0.125 verified against execution artifacts."),
    )
    v2 = reg.versioning.create_snapshot(
        owner_id="user-a",
        manuscript=reg.repo.get_manuscript("user-a", ms["id"]),  # type: ignore[arg-type]
        sections=reg.repo.list_sections("user-a", ms["id"]),
        citations=[],
        artifacts=[],
        change_summary="Refined results wording",
        created_by="user-a",
    )
    diff = reg.versioning.compare_versions(
        owner_id="user-a", manuscript_id=ms["id"], base_version_id=v1["id"], target_version_id=v2["id"]
    )
    assert any(sd["change_type"] == "modified" for sd in diff["section_diffs"])

    v3 = reg.versioning.restore_as_new_version(
        owner_id="user-a", manuscript_id=ms["id"], version_id=v1["id"], restored_by="user-a"
    )
    assert v3["version_number"] == 3

    # Figures & tables preserve real artifact IDs and checksums; workflow diagram flagged illustrative
    fig_real = reg.generate_figure("user-a", ms["id"], FigureGenerateInput(figure_type="metric_comparison"))
    assert fig_real["illustrative"] is False
    assert len(fig_real["source_artifact_ids"]) == 1
    assert fig_real["checksum"]

    fig_ill = reg.generate_figure("user-a", ms["id"], FigureGenerateInput(figure_type="research_workflow"))
    assert fig_ill["illustrative"] is True
    assert "ILLUSTRATIVE" in fig_ill["caption"]

    tab = reg.generate_table("user-a", ms["id"], TableGenerateInput(table_type="main_evaluation_results"))
    assert "0.125" in tab["rendered_markdown"]

    # Missing stat report rejects confidence_intervals figure instead of fabricating
    with pytest.raises(ResearchInputValidationError, match="StatisticalAnalysisReport"):
        reg.generate_figure("user-a", ms["id"], FigureGenerateInput(figure_type="confidence_intervals"))

    # Draft manuscript cannot be exported until approved
    with pytest.raises(ResearchInputValidationError, match="approved"):
        reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="markdown"))

    # Validate claims cleanly & approve
    reg.validate_claims("user-a", ms["id"])
    approved = reg.approve_manuscript("user-a", ms["id"], ManuscriptReviewActionInput(change_summary="Final approval"))
    assert approved["manuscript"]["status"] == "approved"

    # Markdown, LaTeX, PDF and DOCX (python-docx is a dependency) succeed with real checksums
    exp_md = reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="markdown"))
    exp_tex = reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="latex"))
    exp_pdf = reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="pdf"))
    assert exp_md["export_status"] == "completed" and len(exp_md["checksum"]) == 64
    assert exp_tex["export_status"] == "completed" and exp_tex["filename"].endswith(".tex")
    assert exp_pdf["export_status"] == "completed" and exp_pdf["size_bytes"] > 200

    exp_docx = reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="docx"))
    assert exp_docx["export_status"] == "completed" and exp_docx["filename"].endswith(".docx")

    # Asking again for the same version, format and venue returns the export already made.
    again = reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="docx"))
    assert again["id"] == exp_docx["id"]

    # Without python-docx the capability is reported honestly instead of failing obscurely
    # (for a new export: another venue, so the existing DOCX is not simply returned).
    import importlib.util as _ilu

    real_find_spec = _ilu.find_spec
    monkeypatch.setattr(_ilu, "find_spec", lambda name, *a: None if name == "docx" else real_find_spec(name, *a))
    with pytest.raises(UnsupportedExportCapabilityError, match="python-docx"):
        reg.export_manuscript("user-a", ms["id"], ManuscriptExportInput(export_format="docx", target_venue="Another venue"))
