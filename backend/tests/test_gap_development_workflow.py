"""Comprehensive tests for Verified Research Gap Development Eligibility, Snapshot Binding, and 7-Stage Workflow."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


import api.routes.gap_development as gap_dev_routes
import api.routes.gap_investigation as gap_inv_routes
from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository
from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.evaluation import (
    EvaluationMetricResult,
    ModelEvaluation,
)
from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.gap_development import GapDevelopmentWorkspace
from database.models.gap_investigation import (
    GapDecisionRecord,
    GapFinalizedSnapshot,
    GapInvestigationSession,
    GapProposal,
    GapRelationship,
    ResearchGap,
    ResearchGapVersion,
)
from database.models.research_code_workspace import (
    CodeGenerationVersion,
    CodeWorkspaceFile,
    ResearchCodeProject,
)
from database.models.research_dataset import (
    DatasetInspectionReport,
    DatasetSplit,
    DatasetVersion,
    ResearchDataset,
)
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import (
    ExecutionEvent,
    ExecutionJob,
    ExecutionLogEntry,
)
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import (
    ModelArchitectureVersion,
    ModelDesign,
)
from database.models.research_workspace import (
    ResearchChatMessage,
    ResearchConversation,
    ResearchProject,
)
from execution.code_workspace.project_manager import CodeWorkspaceProjectManager
from main import app
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError
from research_core.services.gap_development import (
    GapDevelopmentService,
    VerifiedGapEligibilityService,
)


def _sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [
        AnalysisReport.__table__,
        ResearchProject.__table__,
        ResearchGap.__table__,
        ResearchGapVersion.__table__,
        GapFinalizedSnapshot.__table__,
        GapRelationship.__table__,
        GapDecisionRecord.__table__,
        GapProposal.__table__,
        GapDevelopmentWorkspace.__table__,
        GapVerificationReport.__table__,
        GapEvidence.__table__,
        ResearchHypothesis.__table__,
        SolutionDesign.__table__,
        ResearchMethodology.__table__,
        ResearchEnvironment.__table__,
        ResearchDataset.__table__,
        DatasetVersion.__table__,
        DatasetInspectionReport.__table__,
        DatasetSplit.__table__,
        ModelDesign.__table__,
        ModelArchitectureVersion.__table__,
        ResearchCodeProject.__table__,
        CodeGenerationVersion.__table__,
        CodeWorkspaceFile.__table__,
        ExecutionJob.__table__,
        ExecutionLogEntry.__table__,
        ExecutionEvent.__table__,
        ResearchExperiment.__table__,
        ExperimentConfigVersion.__table__,
        ExperimentRun.__table__,
        ModelEvaluation.__table__,
        EvaluationMetricResult.__table__,
    ]
    for tbl in tables:
        tbl.create(bind=engine, checkfirst=True)

    from sqlalchemy import text as sa_text
    from sqlalchemy.schema import CreateTable

    conv_ddl = str(CreateTable(ResearchConversation.__table__).compile(engine)).replace("::jsonb", "")
    msg_ddl = str(CreateTable(ResearchChatMessage.__table__).compile(engine)).replace("::jsonb", "")
    sess_ddl = str(CreateTable(GapInvestigationSession.__table__).compile(engine)).replace("::jsonb", "")
    with engine.begin() as conn:
        conn.execute(sa_text(conv_ddl))
        conn.execute(sa_text(msg_ddl))
        conn.execute(sa_text(sess_ddl))

    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_project(factory, owner_id: str = "researcher-1", external_id: str = "proj-dev-1") -> dict[str, str]:
    with factory.begin() as session:
        proj = ResearchProject(
            owner_id=owner_id,
            external_id=external_id,
            name="Dysarthric ASR Study",
            description="Speech robustness",
        )
        session.add(proj)
        session.flush()
        return {"id": str(proj.id), "external_id": external_id, "owner_id": owner_id}


def _seed_dataset_and_env(factory, owner_id: str, project_id: str) -> dict[str, str]:
    proj_uuid = uuid.UUID(project_id)
    with factory.begin() as session:
        ds = ResearchDataset(
            owner_id=owner_id,
            project_id=proj_uuid,
            name="TORGO Subset",
            domain_id="speech",
            format_name="csv",
            metadata_json={},
            status="ready",
        )
        session.add(ds)
        session.flush()
        dver = DatasetVersion(
            dataset_id=ds.id,
            project_id=proj_uuid,
            owner_id=owner_id,
            version_number=1,
            storage_uri="file:///datasets/torgo.csv",
            relative_path="torgo.csv",
            filename="torgo.csv",
            sha256="a" * 64,
            size_bytes=1024,
            manifest={},
            schema_summary={"columns": ["audio_path", "transcript"]},
            status="ready",
            is_locked=True,
        )
        session.add(dver)
        session.flush()
        ds.latest_version_id = dver.id
        insp = DatasetInspectionReport(
            dataset_id=ds.id,
            version_id=dver.id,
            project_id=proj_uuid,
            owner_id=owner_id,
            domain_id="speech",
            detected_format="csv",
            measured_facts={"row_count": 200},
            inferred_suggestions={},
            validation_status="passed",
            validation_report={"valid": True},
        )
        session.add(insp)
        session.flush()
        dver.inspection_report_id = insp.id
        split = DatasetSplit(
            dataset_id=ds.id,
            version_id=dver.id,
            project_id=proj_uuid,
            owner_id=owner_id,
            name="speaker_disjoint_v1",
            strategy="group",
            random_seed=42,
            split_ratios={"train": 0.7, "validation": 0.15, "test": 0.15},
            record_counts={"train": 140, "validation": 30, "test": 30},
            split_assignments={},
            leakage_check_passed=True,
            status="approved",
            approved_by=owner_id,
        )
        session.add(split)
        env = ResearchEnvironment(
            owner_id=owner_id,
            project_id=proj_uuid,
            environment_name="local-pytorch-cpu",
            operating_system="Windows",
            python_executable="python",
            python_version="3.13",
            framework="pytorch",
            framework_version="2.5.0",
            compute_provider="local",
            device_type="cpu",
            storage_config={},
            environment_config={},
            validation_status="valid",
            validation_report={"valid": True},
            is_active=True,
        )
        session.add(env)
        session.flush()
        return {
            "dataset_id": str(ds.id),
            "dataset_version_id": str(dver.id),
            "dataset_split_id": str(split.id),
            "environment_id": str(env.id),
        }


def _sync_single_gap(gap_repo: PostgresGapInvestigationRepository, owner_id: str, project_id: str) -> dict[str, Any]:
    synced = gap_repo.sync_discovered_gaps(
        owner_id,
        project_id,
        [
            {
                "external_gap_key": "G1",
                "title": "Speaker-disjoint scattering generalization",
                "description": "Unverified generalizable acoustic features across unseen dysarthric speakers.",
                "research_question": "Does a trainable scattering filterbank lower unseen speaker WER?",
                "primary_dimension": "architectural",
                "confidence": "high",
                "why_it_matters": "Improves clinical speech accessibility.",
                "originating_papers": ["paper_alpha.pdf"],
                "known_limitations": ["Small public speaker pool"],
                "unresolved_assumptions": ["SNR stays above 10 dB"],
            }
        ],
    )
    return synced[0]


def test_eligibility_gate_rejects_non_verified_missing_or_tampered_snapshots_and_wrong_owner():
    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_repo = PostgresGapDevelopmentRepository(session_factory=factory)
    dev_svc = GapDevelopmentService(dev_repo)
    proj = _seed_project(factory, owner_id="owner-a")
    gap = _sync_single_gap(gap_repo, "owner-a", proj["id"])

    # 1. Active gap rejected
    with pytest.raises(ResearchInputValidationError, match="Only verified research gaps"):
        dev_svc.start_development("owner-a", gap["id"])

    # 2. Investigating gap rejected
    gap_repo.start_or_restore_investigation("owner-a", gap["id"])
    with pytest.raises(ResearchInputValidationError, match="current status: 'investigating'"):
        dev_svc.start_development("owner-a", gap["id"])

    # 3. Discarded gap rejected
    gap_repo.discard_gap("owner-a", gap["id"], reason="Duplicate")
    with pytest.raises(ResearchInputValidationError, match="Discarded research gaps cannot enter"):
        dev_svc.start_development("owner-a", gap["id"])

    # 4. Restore -> verify -> finalize (approved immutable snapshot)
    gap_repo.restore_gap("owner-a", gap["id"], reason="Needed")
    gap_repo.start_or_restore_investigation("owner-a", gap["id"])
    verified_gap = gap_repo.finalize_gap("owner-a", gap["id"], final_notes="Locked for dev", confirmed=True)
    assert verified_gap["status"] == "verified"

    # 5. Wrong owner rejected
    with pytest.raises(OwnershipViolationError):
        dev_svc.start_development("owner-b", gap["id"])

    # 6. Corrupted checksum digest rejected
    with factory.begin() as session:
        snap_row = session.get(GapFinalizedSnapshot, uuid.UUID(verified_gap["finalized_snapshot_id"]))
        assert snap_row is not None
        snap_row.title = "SILENTLY TAMPERED TITLE"
    with pytest.raises(ResearchInputValidationError, match="checksum"):
        dev_svc.start_development("owner-a", gap["id"])


def test_full_7_stage_development_workflow_provenance_reopen_and_backward_revision(tmp_path):
    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_repo = PostgresGapDevelopmentRepository(session_factory=factory)
    dev_svc = GapDevelopmentService(dev_repo, workspace_manager=CodeWorkspaceProjectManager(tmp_path / "code"))
    proj = _seed_project(factory, owner_id="owner-1")
    infra = _seed_dataset_and_env(factory, "owner-1", proj["id"])
    gap = _sync_single_gap(gap_repo, "owner-1", proj["id"])

    gap_repo.start_or_restore_investigation("owner-1", gap["id"])
    verified_gap = gap_repo.finalize_gap("owner-1", gap["id"], final_notes="Approved snapshot v1", confirmed=True)

    started = dev_svc.start_development("owner-1", gap["id"])
    assert started["created"] is True
    ws = started["workspace"]
    snap_id = verified_gap["finalized_snapshot_id"]
    snap_digest = ws["snapshot_digest"]
    assert ws["frozen_snapshot"]["title"] == gap["title"]
    assert ws["live_gap_state"]["is_snapshot_active"] is True

    # Stage 1: Manual hypothesis (starts as proposed, never auto-approved)
    h_res = dev_svc.create_hypothesis(
        "owner-1",
        ws["id"],
        {
            "title": "H1: Trainable Scattering reduces unseen-speaker WER",
            "problem_statement": "Static filterbanks degrade under dysarthria.",
            "hypothesis_statement": "Adaptive Morlet scattering lowers WER on unseen speakers.",
            "expected_outcome": "At least 10% relative WER improvement.",
            "validation_criteria": ["Evaluate paired t-test on unseen speakers"],
        },
    )
    hyp = h_res["hypothesis"]
    assert hyp["status"] == "proposed"
    assert hyp["finalized_snapshot_id"] == snap_id
    assert hyp["snapshot_digest"] == snap_digest
    assert hyp["development_workspace_id"] == ws["id"]

    # Unapproved hypothesis cannot enter solution design
    with pytest.raises(ResearchInputValidationError, match="approved hypothesis"):
        dev_svc.create_solution(
            "owner-1",
            ws["id"],
            hyp["id"],
            {
                "title": "S1",
                "model_strategy": "custom_from_scratch",
                "research_problem": "P",
                "proposed_approach": "A",
                "technical_reasoning": "R",
            },
        )

    # Approve Hypothesis -> advances workspace stage to solution_design while gap status stays verified
    h_app = dev_svc.update_hypothesis("owner-1", ws["id"], hyp["id"], {"status": "approved"})
    assert h_app["workspace"]["current_stage"] == "solution_design"
    assert h_app["workspace"]["stage_statuses"]["hypothesis"] == "completed"

    # Stage 2: Pretrained adaptation without justification is rejected
    with pytest.raises(ResearchInputValidationError):
        dev_svc.create_solution(
            "owner-1",
            ws["id"],
            hyp["id"],
            {
                "title": "Pretrained fallback",
                "model_strategy": "pretrained_adaptation",
                "pretrained_justification": "",
                "research_problem": "P",
                "proposed_approach": "Fine-tune Whisper",
                "technical_reasoning": "Skip custom architecture",
            },
        )

    # Create & approve custom_from_scratch solution
    s_res = dev_svc.create_solution(
        "owner-1",
        ws["id"],
        hyp["id"],
        {
            "title": "Custom Scattering-Conformer",
            "model_strategy": "custom_from_scratch",
            "research_problem": "Generalization under dysarthria",
            "proposed_approach": "Parametric Morlet frontend + lightweight Conformer blocks",
            "technical_reasoning": "Preserves modulation invariance without large pretrained weights",
            "limitations": ["Needs careful spectral initialization"],
        },
    )
    sol = s_res["solution_design"]
    assert sol["finalized_snapshot_id"] == snap_id
    s_app = dev_svc.update_solution("owner-1", ws["id"], sol["id"], {"status": "approved"})
    assert s_app["workspace"]["current_stage"] == "methodology"

    # Stage 3: Methodology creation, version update, and approval
    m_res = dev_svc.create_or_generate_methodology(
        "owner-1",
        ws["id"],
        sol["id"],
        mode="manual",
        payload={
            "title": "Speaker-Disjoint Scattering Protocol",
            "architecture_description": "Scattering frontend into 4 Conformer layers",
            "component_descriptions": ["Learnable Morlet Filterbank", "Conformer Encoder", "CTC Head"],
            "data_preprocessing": ["16kHz resampling", "CMVN"],
            "dataset_split_strategy": "Speaker-disjoint 70/15/15 split",
            "baseline_methods": ["Standard Log-Mel Conformer"],
            "proposed_method": "Scattering-Conformer",
            "training_strategy": "AdamW with cosine annealing",
            "hyperparameters": {"lr": 0.001, "epochs": 30},
            "evaluation_metrics": ["wer", "cer"],
            "ablation_studies": ["Freeze scattering bandwidths"],
            "approve": True,
        },
    )
    meth = m_res["methodology"]
    assert meth["finalized_snapshot_id"] == snap_id
    dev_svc.update_or_approve_methodology(
        "owner-1",
        ws["id"],
        meth["id"],
        {"training_strategy": "AdamW + SpecAugment", "change_summary": "Add SpecAugment"},
        approve=True,
    )

    # Stage 4: Custom Model Architecture design & approval
    arch_res = dev_svc.create_or_generate_architecture(
        "owner-1",
        ws["id"],
        mode="manual",
        architecture_spec={
            "model_name": "ScatterConformerV1",
            "description": "Custom spectral scattering + conformer",
            "research_hypothesis_id": hyp["id"],
            "solution_design_id": sol["id"],
            "methodology_id": meth["id"],
            "dataset_version_id": infra["dataset_version_id"],
            "environment_id": infra["environment_id"],
            "domain_id": "speech",
            "framework": "pytorch",
            "model_strategy": "custom_from_scratch",
            "architecture_type": "sequence_encoder",
            "input_specification": {"shape": ["B", 1, 16000], "dtype": "float32"},
            "output_specification": {"shape": ["B", "T", 32], "dtype": "float32"},
            "components": [
                {
                    "component_id": "conv_in",
                    "registry_key": "conv1d",
                    "category": "convolution",
                    "config": {"in_channels": 1, "out_channels": 64, "kernel_size": 5},
                    "input_shape": ["B", 1, 16000],
                    "output_shape": ["B", 64, 3200],
                },
                {
                    "component_id": "head",
                    "registry_key": "linear_dense",
                    "category": "dense",
                    "config": {"in_features": 64, "out_features": 32},
                    "input_shape": ["B", 3200, 64],
                    "output_shape": ["B", 3200, 32],
                },
            ],
            "component_connections": [{"source": "conv_in", "target": "head"}],
            "loss_functions": ["ctc_loss"],
            "evaluation_metrics": ["wer"],
            "limitations": ["Single-channel audio"],
            "assumptions": ["16kHz input"],
        },
    )
    model_design = arch_res["model_designs"][0]
    assert model_design["finalized_snapshot_id"] == snap_id
    reviewed_model = dev_svc.review_architecture("owner-1", ws["id"], model_design["id"], status="approved")["model_design"]

    # Stage 5: the computer can be chosen on its own, before any dataset exists,
    # so the code can be test-run on synthetic data. Locking still needs data.
    env_only = dev_svc.save_experiment_plan(
        "owner-1", ws["id"], environment_id=infra["environment_id"], mark_completed=False
    )["workspace"]
    assert env_only["selected_environment_id"] == infra["environment_id"]
    assert not env_only.get("selected_dataset_split_id")
    assert env_only["stage_statuses"]["experiment_planning"] == "in_progress"
    with pytest.raises(ResearchInputValidationError, match="needs a dataset version and a split"):
        dev_svc.save_experiment_plan("owner-1", ws["id"], environment_id=infra["environment_id"])

    # Stage 5: Experiment planning
    plan_res = dev_svc.save_experiment_plan(
        "owner-1",
        ws["id"],
        dataset_version_id=infra["dataset_version_id"],
        dataset_split_id=infra["dataset_split_id"],
        environment_id=infra["environment_id"],
    )
    assert plan_res["workspace"]["current_stage"] == "implementation"

    # Stage 6: Code generation & approval (static only, never executed inside FastAPI)
    code_res = dev_svc.generate_code(
        "owner-1",
        ws["id"],
        reviewed_model["id"],
        project_name="scatter_conformer_pkg",
        dataset_split_id=infra["dataset_split_id"],
    )
    cp = code_res["code_project"]
    assert cp["finalized_snapshot_id"] == snap_id
    approved_cp = dev_svc.approve_code_project("owner-1", ws["id"], cp["id"])["code_project"]
    assert approved_cp["review_status"] == "approved"

    # Backward stage revision preserves all created artifacts & logs transition
    revised_ws = dev_svc.transition_stage("owner-1", ws["id"], "hypothesis", note="Refine variable phrasing")
    assert revised_ws["current_stage"] == "hypothesis"
    assert len(revised_ws["artifacts"]["model_designs"]) == 1
    assert len(revised_ws["artifacts"]["code_projects"]) == 1
    assert any(h["action"] == "stage_revised" for h in revised_ws["stage_history"])

    # Stage 7: Experiment creation inherits snapshot provenance
    from research_core.schemas.experiment_tracking import ExperimentCreateInput

    exp_res = dev_svc.create_experiment(
        "owner-1",
        ws["id"],
        ExperimentCreateInput(
            name="Exp 1",
            research_objective="Measure unseen speaker WER",
            configuration={
                "hypothesis_id": hyp["id"],
                "solution_design_id": sol["id"],
                "methodology_id": meth["id"],
                "model_design_id": reviewed_model["id"],
                "architecture_version_id": reviewed_model["latest_version_id"],
                "code_project_id": approved_cp["id"],
                "code_generation_version_id": code_res["version"]["id"],
                "dataset_version_id": infra["dataset_version_id"],
                "dataset_split_id": infra["dataset_split_id"],
                "environment_id": infra["environment_id"],
                "framework": "pytorch",
            },
        ),
    )
    assert exp_res["experiment"]["finalized_snapshot_id"] == snap_id
    assert exp_res["experiment"]["snapshot_digest"] == snap_digest

    # Reopening the verified gap blocks new mutations, preserves historical snapshot-bound artifacts,
    # and re-approving creates a new snapshot + new workspace while keeping historical records readable!
    reopened = gap_repo.reopen_gap("owner-1", gap["id"], reason="Need additional noise evidence")
    assert reopened["status"] == "investigating"
    assert reopened["finalized_snapshot_id"] is None

    with pytest.raises(ResearchInputValidationError, match="Only verified research gaps"):
        dev_svc.create_hypothesis(
            "owner-1",
            ws["id"],
            {
                "title": "Blocked after reopen",
                "problem_statement": "P",
                "hypothesis_statement": "H",
                "expected_outcome": "E",
                "validation_criteria": ["V"],
            },
        )

    historical_view = dev_svc.get_workspace("owner-1", ws["id"])
    assert historical_view["live_gap_state"]["is_reopened_or_superseded"] is True
    assert historical_view["frozen_snapshot"]["id"] == snap_id
    assert len(historical_view["artifacts"]["experiments"]) == 1

    # Re-approve gap -> new snapshot -> new workspace superseding previous active workspace
    v2_gap = gap_repo.finalize_gap("owner-1", gap["id"], final_notes="Approved v2", confirmed=True)
    assert v2_gap["finalized_snapshot_id"] != snap_id
    ws2_res = dev_svc.start_development("owner-1", gap["id"])
    assert ws2_res["created"] is True
    assert ws2_res["workspace"]["finalized_snapshot_id"] == v2_gap["finalized_snapshot_id"]


def test_gap_development_http_routes_enforce_backend_gate(monkeypatch):
    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_repo = PostgresGapDevelopmentRepository(session_factory=factory)

    monkeypatch.setattr(gap_inv_routes, "_repo", lambda: gap_repo)
    monkeypatch.setattr(gap_dev_routes, "_repo", lambda: dev_repo)

    current = {"user": {"id": "api-user-1", "email": "api-user-1@example.com", "role": "user", "name": "api-user-1"}}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    client = TestClient(app)

    try:
        proj = _seed_project(factory, owner_id="api-user-1")
        gap = _sync_single_gap(gap_repo, "api-user-1", proj["id"])

        # Cannot start development on active gap
        resp = client.post(
            f"/api/v1/research/gaps/{gap['id']}/development/start",
            headers={"X-Research-Client-Id": "api-user-1"},
        )
        assert resp.status_code == 422

        # Investigate + finalize -> start development succeeds
        gap_repo.start_or_restore_investigation("api-user-1", gap["id"])
        fin_resp = client.post(
            f"/api/v1/research/gaps/{gap['id']}/finalize",
            headers={"X-Research-Client-Id": "api-user-1"},
            json={"final_notes": "Approved", "confirmed": True},
        )
        assert fin_resp.status_code == 200
        assert fin_resp.json()["status"] == "verified"

        start_resp = client.post(
            f"/api/v1/research/gaps/{gap['id']}/development/start",
            headers={"X-Research-Client-Id": "api-user-1"},
        )
        assert start_resp.status_code == 200
        ws = start_resp.json()["workspace"]
        assert ws["frozen_snapshot"]["id"] == fin_resp.json()["finalized_snapshot_id"]

        # Create manual hypothesis via workspace endpoint
        hyp_resp = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "api-user-1"},
            json={
                "mode": "manual",
                "title": "H-API",
                "problem_statement": "Problem",
                "hypothesis_statement": "Statement",
                "expected_outcome": "Outcome",
                "validation_criteria": ["Metric check"],
            },
        )
        assert hyp_resp.status_code == 200
        assert hyp_resp.json()["hypothesis"]["finalized_snapshot_id"] == ws["finalized_snapshot_id"]
    finally:
        app.dependency_overrides.clear()


def test_atomic_idempotent_approval_rollback_and_cross_gap_snapshot_rejection(monkeypatch):
    from sqlalchemy import func, select
    import adapters.persistence.postgres_gap_investigation as gap_pg_mod

    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_svc = GapDevelopmentService(PostgresGapDevelopmentRepository(session_factory=factory))
    proj = _seed_project(factory, owner_id="owner-atomic")

    gaps = gap_repo.sync_discovered_gaps(
        "owner-atomic",
        proj["id"],
        [
            {
                "external_gap_key": "G-ATOMIC-1",
                "title": "Primary Gap",
                "description": "Gap 1 description",
                "primary_dimension": "architectural",
            },
            {
                "external_gap_key": "G-ATOMIC-2",
                "title": "Secondary Gap",
                "description": "Gap 2 description",
                "primary_dimension": "dataset",
            },
        ],
    )
    gap1 = next(g for g in gaps if g["external_gap_key"] == "G-ATOMIC-1")
    gap2 = next(g for g in gaps if g["external_gap_key"] == "G-ATOMIC-2")

    gap_repo.start_or_restore_investigation("owner-atomic", gap1["id"])
    gap_repo.start_or_restore_investigation("owner-atomic", gap2["id"])

    # 9. Simulate snapshot integrity failure mid-finalization -> full rollback, gap stays investigating
    def _boom(_payload):
        return "not-a-valid-sha256"

    monkeypatch.setattr(gap_pg_mod, "_snapshot_checksum", _boom)
    with pytest.raises(ResearchInputValidationError, match="SHA-256"):
        gap_repo.finalize_gap("owner-atomic", gap1["id"], final_notes="Should roll back", confirmed=True)
    monkeypatch.undo()

    after_rollback = gap_repo.get_gap_detail("owner-atomic", gap1["id"])
    assert after_rollback["status"] == "investigating"
    assert after_rollback["finalized_snapshot_id"] is None
    assert after_rollback["development_eligible"] is False

    # 1, 2, 3, 4. Valid atomic approval creates + links snapshot & sets derived eligibility fields
    verified1 = gap_repo.finalize_gap("owner-atomic", gap1["id"], final_notes="Approved clean", confirmed=True)
    assert verified1["status"] == "verified"
    assert verified1["development_eligible"] is True
    assert verified1["approved_snapshot_id"] == verified1["finalized_snapshot_id"]
    assert verified1["approved_snapshot_version"] == 1
    assert "proceed_to_development" in verified1["allowed_actions"]

    # 10. Repeated approval with unchanged content is idempotent (zero duplicate snapshots)
    verified1_again = gap_repo.finalize_gap("owner-atomic", gap1["id"], final_notes="Re-click", confirmed=True)
    assert verified1_again["finalized_snapshot_id"] == verified1["finalized_snapshot_id"]
    with factory() as session:
        snap_count = session.scalar(
            select(func.count()).select_from(GapFinalizedSnapshot).where(
                GapFinalizedSnapshot.research_gap_id == uuid.UUID(gap1["id"])
            )
        )
        assert snap_count == 1

    # 7. Snapshot belonging to another gap is rejected by both eligibility & API metadata
    verified2 = gap_repo.finalize_gap("owner-atomic", gap2["id"], final_notes="Approved G2", confirmed=True)
    with factory.begin() as session:
        row1 = session.get(ResearchGap, uuid.UUID(gap1["id"]))
        assert row1 is not None
        row1.finalized_snapshot_id = uuid.UUID(verified2["finalized_snapshot_id"])

    cross_detail = gap_repo.get_gap_detail("owner-atomic", gap1["id"])
    assert cross_detail["development_eligible"] is False
    assert "proceed_to_development" not in cross_detail["allowed_actions"]
    assert "complete_snapshot_approval" in cross_detail["allowed_actions"]
    with pytest.raises(ResearchInputValidationError, match="does not belong"):
        dev_svc.start_development("owner-atomic", gap1["id"])


def test_legacy_verified_gap_without_snapshot_exposes_ineligibility_and_recovers_safely():
    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_svc = GapDevelopmentService(PostgresGapDevelopmentRepository(session_factory=factory))
    proj = _seed_project(factory, owner_id="owner-legacy")
    gap = _sync_single_gap(gap_repo, "owner-legacy", proj["id"])

    # Simulate legacy verification_completed gap migrated directly to verified without snapshot
    with factory.begin() as session:
        row = session.get(ResearchGap, uuid.UUID(gap["id"]))
        assert row is not None
        row.status = "verified"
        row.previous_status = "investigating"
        row.last_verification_status = "verified"
        row.finalized_snapshot_id = None

    listed = gap_repo.list_project_gaps("owner-legacy", proj["id"])
    assert listed[0]["status"] == "verified"
    assert listed[0]["development_eligible"] is False
    assert listed[0]["approved_snapshot_id"] is None
    assert "proceed_to_development" not in listed[0]["allowed_actions"]
    assert "complete_snapshot_approval" in listed[0]["allowed_actions"]

    # 6. Cannot start development without snapshot
    with pytest.raises(ResearchInputValidationError, match="missing an approved immutable snapshot"):
        dev_svc.start_development("owner-legacy", gap["id"])

    # Explicit researcher recovery creates immutable snapshot -> enables development
    recovered = gap_repo.finalize_gap(
        "owner-legacy",
        gap["id"],
        final_notes="Explicit researcher recovery approval",
        confirmed=True,
    )
    assert recovered["status"] == "verified"
    assert recovered["development_eligible"] is True
    assert recovered["approved_snapshot_id"] is not None
    assert "proceed_to_development" in recovered["allowed_actions"]

    started = dev_svc.start_development("owner-legacy", gap["id"])
    assert started["created"] is True
    assert started["workspace"]["finalized_snapshot_id"] == recovered["approved_snapshot_id"]


def test_hypothesis_generation_interactive_verification_gemini_errors_idempotency_and_persistence(monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.exc import SQLAlchemyError
    from research_core.exceptions import ProviderGenerationError
    from research_core.providers.llm.base import LLMProvider, LLMResponse

    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_repo = PostgresGapDevelopmentRepository(session_factory=factory)

    proj = _seed_project(factory, owner_id="owner-hyp")
    gap = _sync_single_gap(gap_repo, "owner-hyp", proj["id"])
    gap_repo.start_or_restore_investigation("owner-hyp", gap["id"])

    # Seed a verification report using interactive vocabulary ('verified', 'confirmed_gap')
    # which previously crashed GapVerificationReportData.model_validate(...) with ValidationError -> HTTP 500!
    gap_repo.save_verification_result(
        "owner-hyp",
        gap["id"],
        {
            "verification_status": "verified",
            "novelty_verdict": "confirmed_gap",
            "summary": "Confirmed open across unseen dysarthric corpora.",
            "supporting_count": 2,
            "contradicting_count": 0,
            "evidence": [
                {
                    "source_title": "Unseen Dysarthric Corpus Study",
                    "source_identifier_or_url": "https://example.org/paper1",
                    "evidence_type": "academic_literature",
                    "classification": "supporting",
                    "explanation": "Reports drop on cross-corpus speakers.",
                    "confidence": "high",
                    "limitations": "Small speaker cohort",
                }
            ],
        },
        mode="combined",
    )
    verified = gap_repo.finalize_gap("owner-hyp", gap["id"], final_notes="Locked v1", confirmed=True)
    ws = GapDevelopmentService(dev_repo).start_development("owner-hyp", gap["id"])["workspace"]

    class _ScriptedProvider(LLMProvider):
        def __init__(self) -> None:
            self.calls = 0
            self.mode = "ok"
            self.last_prompt = ""
            self.last_schema = None

        def generate(
            self,
            prompt: str | list[Any],
            *,
            model: str | None = None,
            temperature: float = 0.2,
            response_mime_type: str | None = None,
            response_schema: Any | None = None,
        ) -> LLMResponse:
            self.calls += 1
            self.last_prompt = str(prompt)
            self.last_schema = response_schema
            if self.mode == "503":
                raise ProviderGenerationError(
                    "Service unavailable",
                    diagnostics={
                        "provider_error_classification": "transient_server_error",
                        "http_status": 503,
                        "correlation_id": "corr-503",
                    },
                )
            if self.mode == "429":
                raise ProviderGenerationError(
                    "Quota exceeded",
                    diagnostics={
                        "provider_error_classification": "daily_quota_exceeded",
                        "http_status": 429,
                        "correlation_id": "corr-429",
                    },
                )
            if self.mode == "bad_json":
                return LLMResponse(text="not-json{{{", model="stub", provider="stub")
            if self.mode == "bad_pydantic":
                return LLMResponse(
                    text=json.dumps(
                        {
                            "hypotheses": [
                                {
                                    "title": "Incomplete hypothesis",
                                    "problem_statement": "Missing stmt",
                                    "hypothesis_statement": "",
                                    "expected_outcome": "",
                                }
                            ]
                        }
                    ),
                    model="stub",
                    provider="stub",
                )
            return LLMResponse(
                text=json.dumps(
                    {
                        "hypotheses": [
                            {
                                "title": "Hypothesis A: Speaker-Invariant Modulation Filters",
                                "problem_statement": "Spectral envelope dominates speaker identity.",
                                "hypothesis_statement": "Normalized modulation filterbanks reduce cross-corpus WER gap.",
                                "expected_outcome": "Lower unseen-corpus WER by >= 8% relative.",
                                "rationale": "Preserves articulatory dynamics across corpora.",
                                "research_question": "Does modulation normalization transfer?",
                                "measurable_variables": [
                                    {"name": "Filterbank type", "role": "Independent", "metric": "categorical", "description": "Scattering vs Log-Mel"},
                                    {"name": "Unseen WER", "role": "Dependent", "metric": "%", "description": "Word error rate"},
                                ],
                                "assumptions": ["16kHz input audio"],
                                "validation_criteria": ["Evaluate paired t-test across UA-Speech and TORGO"],
                                "falsifiable_predictions": ["Gain vanishes if modulation is randomized"],
                                "limitations": ["Tested only on English corpora"],
                            },
                            {
                                "title": "Hypothesis B: Phoneme-Conditioned Domain Alignment",
                                "problem_statement": "Lexical priors overfit prompt scripts.",
                                "hypothesis_statement": "Phoneme-level adversarial alignment improves spontaneous speech WER.",
                                "expected_outcome": "Higher recall on spontaneous utterances.",
                                "rationale": "Separates phonetic content from speaker dialect.",
                                "research_question": "Does alignment hurt read speech?",
                                "measurable_variables": [
                                    {"name": "Alignment weight", "role": "independent", "metric": "lambda", "description": "Loss scalar"},
                                ],
                                "assumptions": ["Phoneme labels exist for training"],
                                "validation_criteria": ["Out-of-domain test WER drops significantly"],
                                "falsifiable_predictions": ["No gain when prompt-only eval is run"],
                                "limitations": ["Needs phonetic alignments"],
                            },
                        ]
                    }
                ),
                model="gemini-stub",
                provider="gemini",
            )

    provider = _ScriptedProvider()
    monkeypatch.setattr(gap_inv_routes, "_repo", lambda: gap_repo)
    monkeypatch.setattr(gap_dev_routes, "_repo", lambda: dev_repo)
    monkeypatch.setattr(gap_dev_routes, "_llm_provider", lambda: provider)

    current = {"user": {"id": "owner-hyp", "email": "hyp@example.com", "role": "user", "name": "hyp"}}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    client = TestClient(app)

    try:
        # 1, 2, 11. Valid workspace + interactive ('verified'/'confirmed_gap') verification report succeeds cleanly
        ok_resp = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-key-1"},
        )
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert len(body["hypotheses"]) == 2
        assert verified["finalized_snapshot_id"] in provider.last_prompt
        assert provider.last_schema is not None
        for h in body["hypotheses"]:
            assert h["status"] == "proposed"
            assert h["finalized_snapshot_id"] == verified["finalized_snapshot_id"]
            assert h["snapshot_digest"] == ws["snapshot_digest"]
            assert h["development_workspace_id"] == ws["id"]

        # 10. Duplicate request with same idempotency_key returns cached hypotheses without extra LLM calls
        calls_before = provider.calls
        dup_resp = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-key-1"},
        )
        assert dup_resp.status_code == 200
        assert provider.calls == calls_before
        assert [h["id"] for h in dup_resp.json()["hypotheses"]] == [h["id"] for h in body["hypotheses"]]

        # 3. Gemini 503 maps cleanly to HTTP 503 (never bare 500)
        provider.mode = "503"
        r503 = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-503"},
        )
        assert r503.status_code == 503
        assert "corr-503" in r503.json()["detail"]

        # 4. Gemini quota exhaustion maps cleanly to HTTP 429
        provider.mode = "429"
        r429 = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-429"},
        )
        assert r429.status_code == 429
        assert "corr-429" in r429.json()["detail"]

        # 5. Invalid JSON response -> HTTP 502 (parsing error)
        provider.mode = "bad_json"
        r_bad_json = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-bad-json"},
        )
        assert r_bad_json.status_code == 502

        # 6. Pydantic validation failure on generated item -> HTTP 502
        provider.mode = "bad_pydantic"
        r_bad_pyd = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-bad-pyd"},
        )
        assert r_bad_pyd.status_code == 502

        # 7. DB persistence failure returns HTTP 500 with safe message & preserves the 2 prior hypotheses
        provider.mode = "ok"
        orig_save = dev_repo.save_hypotheses_batch

        def _failing_save(*args, **kwargs):
            raise SQLAlchemyError("simulated commit failure SECRET_TOKEN=xyz")

        monkeypatch.setattr(dev_repo, "save_hypotheses_batch", _failing_save)
        r_db_fail = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2, "idempotency_key": "req-db-fail"},
        )
        assert r_db_fail.status_code == 500
        assert "SECRET_TOKEN" not in r_db_fail.json()["detail"]
        monkeypatch.setattr(dev_repo, "save_hypotheses_batch", orig_save)

        with factory() as session:
            existing = session.scalars(
                select(ResearchHypothesis).where(ResearchHypothesis.development_workspace_id == uuid.UUID(ws["id"]))
            ).all()
            assert len(existing) == 2

        # 8. Missing snapshot on gap -> HTTP 422
        with factory.begin() as session:
            gap_row = session.get(ResearchGap, uuid.UUID(gap["id"]))
            assert gap_row is not None
            saved_snap_id = gap_row.finalized_snapshot_id
            gap_row.finalized_snapshot_id = None

        r_no_snap = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "owner-hyp"},
            json={"mode": "generate", "count": 2},
        )
        assert r_no_snap.status_code == 422
        with factory.begin() as session:
            gap_row = session.get(ResearchGap, uuid.UUID(gap["id"]))
            assert gap_row is not None
            gap_row.finalized_snapshot_id = saved_snap_id

        # 9. Wrong owner cannot access workspace -> HTTP 404
        current["user"] = {"id": "other-user", "email": "other@example.com", "role": "user", "name": "other"}
        r_wrong_owner = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/hypotheses",
            headers={"X-Research-Client-Id": "other-user"},
            json={"mode": "generate", "count": 2},
        )
        assert r_wrong_owner.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_stage4_architecture_generation_validation_errors_provenance_and_stage_guard(monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.exc import SQLAlchemyError
    from adapters.persistence.postgres_model_design import PostgresModelDesignRepository
    from database.models.research_model_design import ModelDesign
    from research_core.exceptions import ProviderGenerationError
    from research_core.providers.llm.base import LLMProvider, LLMResponse
    from research_core.services.model_management import (
        architecture_generator as arch_gen_mod,
        model_design_service as model_svc_mod,
    )
    from research_core.services.model_management.component_registry import (
        ComponentDefinition,
        create_default_component_registry,
    )

    factory = _sqlite_session_factory()
    gap_repo = PostgresGapInvestigationRepository(session_factory=factory)
    dev_repo = PostgresGapDevelopmentRepository(session_factory=factory)
    dev_svc = GapDevelopmentService(dev_repo)

    proj = _seed_project(factory, owner_id="owner-arch")
    gap = _sync_single_gap(gap_repo, "owner-arch", proj["id"])
    gap_repo.start_or_restore_investigation("owner-arch", gap["id"])
    verified = gap_repo.finalize_gap("owner-arch", gap["id"], final_notes="Approved v1", confirmed=True)
    ws = dev_svc.start_development("owner-arch", gap["id"])["workspace"]
    snap_id = verified["finalized_snapshot_id"]

    hyp = dev_svc.create_hypothesis(
        "owner-arch",
        ws["id"],
        {
            "title": "Speaker-invariant modulation hypothesis",
            "problem_statement": "Formant variance shifts recognition accuracy",
            "hypothesis_statement": "Modulation scattering improves unseen speaker WER",
            "expected_outcome": "Relative WER reduction >= 8%",
            "validation_criteria": ["Evaluate on unseen UA-Speech speakers"],
        },
    )["hypothesis"]
    dev_svc.update_hypothesis("owner-arch", ws["id"], hyp["id"], {"status": "approved"})

    sol = dev_svc.create_solution(
        "owner-arch",
        ws["id"],
        hyp["id"],
        {
            "title": "Custom Scattering + Conformer",
            "model_strategy": "custom_from_scratch",
            "research_problem": "Cross-corpus formant generalization",
            "proposed_approach": "Build custom frontend + conformer encoder from scratch.",
            "technical_reasoning": "Captures multi-scale articulatory transitions.",
            "limitations": ["Needs spectral initialization"],
        },
    )["solution_design"]
    dev_svc.update_solution("owner-arch", ws["id"], sol["id"], {"status": "approved"})

    # Separate approved solution WITHOUT a methodology to test missing methodology guard (422)
    sol_no_meth = dev_svc.create_solution(
        "owner-arch",
        ws["id"],
        hyp["id"],
        {
            "title": "Unlinked Custom Solution",
            "model_strategy": "custom_from_scratch",
            "research_problem": "Alternative control problem",
            "proposed_approach": "Alternative custom block.",
            "technical_reasoning": "Control baseline.",
            "limitations": ["Baseline control only"],
        },
    )["solution_design"]
    dev_svc.update_solution("owner-arch", ws["id"], sol_no_meth["id"], {"status": "approved"})

    meth_res = dev_svc.create_or_generate_methodology(
        "owner-arch",
        ws["id"],
        sol["id"],
        mode="manual",
        payload={
            "title": "Custom Scattering Protocol",
            "architecture_description": "Custom 1D conv + linear projection",
            "component_descriptions": ["Acoustic Frontend Conv", "Articulatory Dense Projection"],
            "data_preprocessing": ["16kHz resampling", "CMVN"],
            "dataset_split_strategy": "Speaker-disjoint 70/15/15 split",
            "baseline_methods": ["Log-Mel Conformer"],
            "proposed_method": "Modulation scattering + custom 1D conv + linear head",
            "training_strategy": "AdamW with cosine schedule",
            "hyperparameters": {"lr": 0.0003, "epochs": 20},
            "evaluation_metrics": ["wer"],
            "ablation_studies": ["Remove scattering frontend"],
            "approve": True,
        },
    )
    meth = meth_res["methodology"]
    ws_before_arch = meth_res["workspace"]
    initial_history_len = len(ws_before_arch["stage_history"])

    def _valid_candidate_payload(
        *,
        strategy: str = "custom_from_scratch",
        registry_key: str = "conv1d",
        conv_out_channels: int = 64,
        dense_in_features: int = 64,
        dense_input_shape: list[Any] | None = None,
        backbone_name: str = "",
        config_as_json_string: bool = True,
    ) -> str:
        c1_cfg = {"in_channels": 40, "out_channels": conv_out_channels, "kernel_size": 3}
        c2_cfg = {"in_features": dense_in_features, "out_features": 32}
        in_shape = dense_input_shape if dense_input_shape is not None else ["B", 1600, conv_out_channels]
        if config_as_json_string:
            components = [
                {
                    "component_id": "conv_in",
                    "registry_key": registry_key,
                    "category": "convolution",
                    "description": "Acoustic Frontend Conv",
                    "config_json": json.dumps(c1_cfg),
                    "input_shape": ["B", 1600, 40],
                    "output_shape": ["B", 1600, conv_out_channels],
                    "activation": "gelu",
                    "normalization": "layer_norm",
                },
                {
                    "component_id": "proj_head",
                    "registry_key": "linear_dense",
                    "category": "dense",
                    "description": "Articulatory Dense Projection",
                    "config_json": json.dumps(c2_cfg),
                    "input_shape": [str(x) for x in in_shape],
                    "output_shape": ["B", 1600, 32],
                    "activation": "none",
                    "normalization": "none",
                },
            ]
            return json.dumps(
                {
                    "candidates": [
                        {
                            "technical_rationale": "Preserves articulatory modulation cues",
                            "expected_advantages": ["Reduced speaker overfitting"],
                            "expected_limitations": ["Requires 16kHz input"],
                            "dataset_compatibility_notes": "Compatible with 40-dim filterbank features",
                            "compute_feasibility_notes": "Fits single GPU cleanly",
                            "implementation_complexity": "medium",
                            "suggested_baselines": ["Log-Mel Conformer"],
                            "suggested_ablation_studies": ["Remove conv_in modulation frontend"],
                            "unresolved_assumptions": ["Speaker normalization applied"],
                            "gap_alignment_summary": "Targets cross-corpus robustness",
                            "hypothesis_alignment_summary": "Modulation scattering invariance",
                            "architecture_spec": {
                                "model_name": "ScatterNet-Custom",
                                "description": "Two-stage custom encoder",
                                "framework": "pytorch",
                                "model_strategy": strategy,
                                "architecture_type": "custom_encoder",
                                "input_shape": ["B", 1600, 40],
                                "input_modality": "speech_audio",
                                "output_shape": ["B", 1600, 32],
                                "output_description": "32-dim phoneme logits",
                                "components": components,
                                "component_connections": [{"source": "conv_in", "target": "proj_head", "notes": "pass"}],
                                "loss_functions": ["ctc_loss"],
                                "optimization_summary": "AdamW lr=3e-4",
                                "evaluation_metrics": ["wer"],
                                "limitations": ["Requires 16kHz input"],
                                "assumptions": ["Speaker normalization applied"],
                                "activation_functions": ["gelu"],
                                "normalization": ["layer_norm"],
                                "attention_mechanisms": [],
                                "fusion_mechanisms": [],
                                "memory_estimate_notes": "Estimate ~0.4 GB",
                                "complexity_estimate_notes": "Estimate ~2.1 GFLOPs",
                                "pretrained_provenance": {"backbone_name": backbone_name} if backbone_name else {},
                                "pretrained_justification": "Not applicable" if not backbone_name else "Illegitimate shortcut",
                            },
                        }
                    ]
                }
            )
        return json.dumps({"candidates": []})

    class _ScriptedArchProvider(LLMProvider):
        def __init__(self) -> None:
            self.mode = "ok"
            self.last_prompt = ""
            self.last_schema = None

        def generate(
            self,
            prompt: str | list[Any],
            *,
            model: str | None = None,
            temperature: float = 0.2,
            response_mime_type: str | None = None,
            response_schema: Any | None = None,
        ) -> LLMResponse:
            self.last_prompt = str(prompt)
            self.last_schema = response_schema
            if self.mode == "503":
                raise ProviderGenerationError(
                    "Service unavailable",
                    diagnostics={"provider_error_classification": "transient_server_error", "http_status": 503, "correlation_id": "arch-503"},
                )
            if self.mode == "429":
                raise ProviderGenerationError(
                    "Quota exceeded",
                    diagnostics={"provider_error_classification": "daily_quota_exceeded", "http_status": 429, "correlation_id": "arch-429"},
                )
            if self.mode == "timeout":
                raise ProviderGenerationError(
                    "Upstream timeout",
                    diagnostics={"provider_error_classification": "timeout", "http_status": 504, "correlation_id": "arch-504"},
                )
            if self.mode == "bad_json":
                return LLMResponse(text="not valid json{{{", model="gemini-stub", provider="gemini")
            if self.mode == "bad_schema":
                return LLMResponse(text=json.dumps({"candidates": [{"model_name": "Broken"}]}), model="gemini-stub", provider="gemini")
            if self.mode == "unknown_component":
                return LLMResponse(text=_valid_candidate_payload(registry_key="nonexistent_quantum_layer"), model="gemini-stub", provider="gemini")
            if self.mode == "shape_mismatch":
                return LLMResponse(
                    text=_valid_candidate_payload(conv_out_channels=64, dense_input_shape=["B", 1600, 128]),
                    model="gemini-stub",
                    provider="gemini",
                )
            if self.mode == "pytorch_only_component":
                return LLMResponse(text=_valid_candidate_payload(registry_key="pytorch_only_block"), model="gemini-stub", provider="gemini")
            if self.mode == "silent_pretrained_strategy":
                return LLMResponse(text=_valid_candidate_payload(strategy="pretrained_adaptation"), model="gemini-stub", provider="gemini")
            if self.mode == "silent_pretrained_backbone":
                return LLMResponse(text=_valid_candidate_payload(strategy="custom_from_scratch", backbone_name="wav2vec2-base"), model="gemini-stub", provider="gemini")
            return LLMResponse(text=_valid_candidate_payload(), model="gemini-stub", provider="gemini")

    provider = _ScriptedArchProvider()
    monkeypatch.setattr(gap_inv_routes, "_repo", lambda: gap_repo)
    monkeypatch.setattr(gap_dev_routes, "_repo", lambda: dev_repo)
    monkeypatch.setattr(gap_dev_routes, "_llm_provider", lambda: provider)

    def _custom_registry():
        reg = create_default_component_registry()
        reg.register(
            ComponentDefinition(
                key="pytorch_only_block",
                category="convolution",
                display_name="PyTorch-Only Custom Block",
                description="Supported only in PyTorch",
                supported_frameworks=["pytorch"],
                required_config_keys=["in_channels", "out_channels", "kernel_size"],
            )
        )
        return reg

    monkeypatch.setattr(model_svc_mod, "create_default_component_registry", _custom_registry)
    monkeypatch.setattr(arch_gen_mod, "create_default_component_registry", _custom_registry)

    current = {"user": {"id": "owner-arch", "email": "arch@example.com", "role": "user", "name": "arch"}}
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    client = TestClient(app)

    def _arch_req(**overrides: Any) -> dict[str, Any]:
        payload = {
            "mode": "generate",
            "solution_id": sol["id"],
            "methodology_id": meth["id"],
            "framework": "pytorch",
            "strategies": ["custom_from_scratch"],
            "count": 1,
        }
        payload.update(overrides)
        return payload

    def _count_designs() -> int:
        with factory() as session:
            return len(session.scalars(select(ModelDesign).where(ModelDesign.project_id == uuid.UUID(proj["id"]))).all())

    try:
        # 12. Missing methodology for solution -> HTTP 422, stage history unchanged
        r_no_meth = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/architectures",
            headers={"X-Research-Client-Id": "owner-arch"},
            json=_arch_req(solution_id=sol_no_meth["id"], methodology_id=None),
        )
        assert r_no_meth.status_code == 422
        assert len(dev_svc.get_workspace("owner-arch", ws["id"])["stage_history"]) == initial_history_len

        # 3, 4, 5, 6. Transient 503 / Quota 429 / Timeout 504 / Bad JSON & Schema 502 never advance stage or save partial rows
        for mode_name, expected_code in (
            ("503", 503),
            ("429", 429),
            ("timeout", 504),
            ("bad_json", 502),
            ("bad_schema", 502),
        ):
            provider.mode = mode_name
            resp = client.post(
                f"/api/v1/research/development-workspaces/{ws['id']}/architectures",
                headers={"X-Research-Client-Id": "owner-arch"},
                json=_arch_req(),
            )
            assert resp.status_code == expected_code, f"{mode_name} returned {resp.status_code}: {resp.text}"
            assert _count_designs() == 0
            ws_now = dev_svc.get_workspace("owner-arch", ws["id"])
            assert ws_now["current_stage"] == ws_before_arch["current_stage"]
            assert len(ws_now["stage_history"]) == initial_history_len

        # 7, 8, 9, 10. Validation rejections (unknown component, tensor shape mismatch, framework mismatch, silent pretrained) -> HTTP 422
        for mode_name, req_overrides in (
            ("unknown_component", {}),
            ("shape_mismatch", {}),
            ("pytorch_only_component", {"framework": "jax"}),
            ("silent_pretrained_strategy", {"strategies": ["custom_from_scratch"]}),
            ("silent_pretrained_backbone", {"strategies": ["custom_from_scratch"]}),
        ):
            provider.mode = mode_name
            resp = client.post(
                f"/api/v1/research/development-workspaces/{ws['id']}/architectures",
                headers={"X-Research-Client-Id": "owner-arch"},
                json=_arch_req(**req_overrides),
            )
            assert resp.status_code == 422, f"{mode_name} returned {resp.status_code}: {resp.text}"
            assert _count_designs() == 0
            ws_now = dev_svc.get_workspace("owner-arch", ws["id"])
            assert ws_now["current_stage"] == ws_before_arch["current_stage"]
            assert len(ws_now["stage_history"]) == initial_history_len

        # 11. Database persistence failure -> HTTP 500, zero partial rows, stage unchanged
        provider.mode = "ok"

        def _failing_batch(*args, **kwargs):
            raise SQLAlchemyError("simulated batch commit failure DB_PASSWORD=secret")

        monkeypatch.setattr(PostgresModelDesignRepository, "create_model_designs_batch", _failing_batch)
        r_db = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/architectures",
            headers={"X-Research-Client-Id": "owner-arch"},
            json=_arch_req(),
        )
        assert r_db.status_code == 500
        assert "DB_PASSWORD" not in r_db.json()["detail"]
        assert _count_designs() == 0
        monkeypatch.undo()
        monkeypatch.setattr(gap_inv_routes, "_repo", lambda: gap_repo)
        monkeypatch.setattr(gap_dev_routes, "_repo", lambda: dev_repo)
        monkeypatch.setattr(gap_dev_routes, "_llm_provider", lambda: provider)
        monkeypatch.setattr(model_svc_mod, "create_default_component_registry", _custom_registry)
        monkeypatch.setattr(arch_gen_mod, "create_default_component_registry", _custom_registry)

        # 1, 2, 12. Valid PyTorch custom_from_scratch generation with branch-free _GeminiArchResponseSchema + frozen snapshot
        provider.mode = "ok"
        ok_resp = client.post(
            f"/api/v1/research/development-workspaces/{ws['id']}/architectures",
            headers={"X-Research-Client-Id": "owner-arch"},
            json=_arch_req(),
        )
        assert ok_resp.status_code == 200, ok_resp.text
        ok_body = ok_resp.json()
        assert len(ok_body["model_designs"]) == 1
        md = ok_body["model_designs"][0]
        assert md["strategy"] == "custom_from_scratch"
        assert md["architecture_spec"]["model_strategy"] == "custom_from_scratch"
        assert md["framework"] == "pytorch"
        assert md["finalized_snapshot_id"] == snap_id
        assert md["snapshot_digest"] == ws["snapshot_digest"]
        assert md["development_workspace_id"] == ws["id"]
        assert md["hypothesis_id"] == hyp["id"]
        assert md["solution_design_id"] == sol["id"]
        assert md["methodology_id"] == meth["id"]
        assert snap_id in provider.last_prompt
        assert provider.last_schema is arch_gen_mod._GeminiArchResponseSchema
        assert md["architecture_spec"]["components"][0]["config"]["out_channels"] == 64
        assert ok_body["workspace"]["stage_statuses"]["architecture"] == "in_progress"
        assert len(ok_body["workspace"]["stage_history"]) == initial_history_len + 1
        assert ok_body["workspace"]["stage_history"][-1]["action"] == "architecture_designed"
    finally:
        app.dependency_overrides.clear()


def test_gemini_provider_retry_and_structured_output_fallback_contract(monkeypatch):
    from types import SimpleNamespace
    from research_core.exceptions import ProviderGenerationError
    from research_core.providers.llm.gemini import GeminiProvider, verify_fallback_compatibility
    from research_core.services.model_management.architecture_generator import _GeminiArchResponseSchema

    # Verify fallback compatibility gate works for structured output schema
    ok_compat, reason = verify_fallback_compatibility("gemini-2.5-flash", require_structured_output=True)
    assert ok_compat is True, reason

    # Ensure transient 503 retries and falls back cleanly, whereas 400 INVALID_ARGUMENT does NOT retry
    prov = GeminiProvider(
        api_key="test-key",
        model="gemini-3.8-flash",
        fallback_model="gemini-2.5-flash",
        max_retries=1,
        request_interval=0.0,
        sleep=lambda _s: None,
    )
    calls: list[str] = []

    def _stub_generate_one(prompt, selected, temperature, mime, schema, *, max_output_tokens=None):
        calls.append(selected)
        if selected == "gemini-3.8-flash":
            raise Exception("503 UNAVAILABLE")
        return SimpleNamespace(text='{"candidates": []}', usage_metadata=None), 0

    monkeypatch.setattr(prov, "_generate_one", _stub_generate_one)
    res = prov.generate("test", response_mime_type="application/json", response_schema=_GeminiArchResponseSchema)
    assert res.model == "gemini-2.5-flash"
    assert calls == ["gemini-3.8-flash", "gemini-2.5-flash"]

    # Non-retryable 400 schema error stops immediately on primary without fallback
    calls.clear()

    def _stub_invalid_schema(*args, **kwargs):
        calls.append("primary")
        raise Exception("400 INVALID_ARGUMENT: constraint has too much branching")

    monkeypatch.setattr(prov, "_generate_one", _stub_invalid_schema)
    with pytest.raises(ProviderGenerationError) as exc_info:
        prov.generate("test", response_mime_type="application/json", response_schema=_GeminiArchResponseSchema)
    assert exc_info.value.diagnostics["provider_error_classification"] == "invalid_structured_output_schema"
    assert calls == ["primary"]

