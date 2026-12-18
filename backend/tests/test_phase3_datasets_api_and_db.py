"""Phase 3 tests for dataset ORM models, Alembic migration, immutable versioning, API routes, and methodology compatibility."""

from __future__ import annotations

import hashlib
import subprocess
import sys
import uuid
from pathlib import Path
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


import api.routes.datasets as dataset_routes
from adapters.persistence.postgres_dataset import PostgresDatasetRepository
from adapters.storage.local_stores import LocalDatasetStore
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.research_dataset import (
    DatasetInspectionReport,
    DatasetSplit,
    DatasetVersion,
    MethodologyDatasetLink,
    ResearchDataset,
)
from database.models.research_lifecycle import (
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_workspace import ResearchProject
from main import app
from research_core.services.dataset_management import DatasetManagementService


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
        ResearchProject.__table__,
        AnalysisReport.__table__,
        GapVerificationReport.__table__,
        ResearchHypothesis.__table__,
        SolutionDesign.__table__,
        ResearchMethodology.__table__,
        ResearchDataset.__table__,
        DatasetVersion.__table__,
        DatasetInspectionReport.__table__,
        DatasetSplit.__table__,
        MethodologyDatasetLink.__table__,
    ]
    for tbl in tables:
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_project_and_methodology(session_factory: Any, *, owner_id: str) -> tuple[str, str]:
    with session_factory() as session:
        with session.begin():
            proj = ResearchProject(
                id=uuid.uuid4(),
                owner_id=owner_id,
                external_id="proj-ext-ds",
                name="Dataset Project",
                description="Phase 3 DB test",
            )
            session.add(proj)
            session.flush()

            hyp = ResearchHypothesis(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                source_gap_id="gap-1",
                title="H1",
                problem_statement="P",
                hypothesis_statement="H",
                expected_outcome="O",
                validation_criteria=["F1"],
                status="approved",
            )
            session.add(hyp)
            session.flush()

            sol = SolutionDesign(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                hypothesis_id=hyp.id,
                title="S1",
                model_strategy="custom_from_scratch",
                research_problem="P",
                proposed_approach="A",
                technical_reasoning="R",
                limitations=["L"],
                status="approved",
            )
            session.add(sol)
            session.flush()

            meth = ResearchMethodology(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                solution_design_id=sol.id,
                title="Methodology v1",
                version=1,
                architecture_description="Custom Net",
                component_descriptions=[{"name": "Block"}],
                data_preprocessing=["standardize"],
                dataset_split_strategy="Stratified 70/15/15 split",
                baseline_methods=["RF"],
                proposed_method="Custom",
                training_strategy="AdamW",
                hyperparameters={"lr": 0.001},
                evaluation_metrics=["Macro-F1"],
            )
            session.add(meth)
            session.flush()
            return str(proj.id), str(meth.id)


def test_alembic_migration_f2a7c8d91e03_generates_dataset_tables_ddl() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "e1f4a9c28b02:head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    for tbl in (
        "research_datasets",
        "dataset_versions",
        "dataset_inspection_reports",
        "dataset_splits",
        "methodology_dataset_links",
    ):
        assert f"CREATE TABLE {tbl}" in proc.stdout


def test_dataset_api_upload_versioning_splits_retention_ownership_and_methodology_compatibility(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session_factory = _sqlite_session_factory()
    proj1_id, meth1_id = _seed_project_and_methodology(session_factory, owner_id="owner-1")
    repo = PostgresDatasetRepository(session_factory=session_factory)
    store = LocalDatasetStore(tmp_path / "datasets", max_bytes=1024 * 1024)

    active_user = {"id": "owner-1"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    monkeypatch.setattr(dataset_routes, "_repository", lambda: repo)
    monkeypatch.setattr(
        dataset_routes,
        "_service",
        lambda: DatasetManagementService(repo, dataset_store=store, max_dataset_bytes=1024 * 1024),
    )

    csv_v1 = (
        b"id,speaker,f1,label\n"
        + b"".join(f"{i},spk{i % 4},{i * 1.5},{'yes' if i % 2 == 0 else 'no'}\n".encode() for i in range(20))
    )
    csv_v2 = (
        b"id,speaker,f1,label\n"
        + b"".join(f"{i},spk{i % 4},{i * 2.0},{'yes' if i % 2 == 0 else 'no'}\n".encode() for i in range(24))
    )

    try:
        client = TestClient(app)

        # 1. Upload initial dataset (v1)
        up_res = client.post(
            f"/api/projects/{proj1_id}/datasets",
            data={"name": "Telemetry Dataset", "domain_id": "tabular_ml", "target_column": "label"},
            files={"file": ("telemetry.csv", csv_v1, "text/csv")},
        )
        assert up_res.status_code == 200
        body = up_res.json()
        ds = body["dataset"]
        v1 = body["latest_version"]
        assert v1["version_number"] == 1
        assert v1["sha256"] == hashlib.sha256(csv_v1).hexdigest()
        assert body["inspection_report"]["measured_facts"]["row_count"] == 20

        # 2. List & get dataset
        assert len(client.get(f"/api/projects/{proj1_id}/datasets").json()["items"]) == 1
        assert client.get(f"/api/datasets/{ds['id']}").status_code == 200

        # 3. Inspect & validate endpoints
        insp_res = client.post(f"/api/datasets/{ds['id']}/inspect", json={"target_column": "label"})
        assert insp_res.status_code == 200
        assert client.get(f"/api/datasets/{ds['id']}/inspection").status_code == 200

        # 4. Upload v2 -> immutable versioning keeps v1 intact and sets parent_version_id
        v2_res = client.post(
            f"/api/datasets/{ds['id']}/versions",
            data={"parent_version_id": v1["id"], "target_column": "label"},
            files={"file": ("telemetry_v2.csv", csv_v2, "text/csv")},
        )
        assert v2_res.status_code == 200
        v2 = v2_res.json()["version"]
        assert v2["version_number"] == 2
        assert v2["parent_version_id"] == v1["id"]
        assert v2["sha256"] != v1["sha256"]

        versions = client.get(f"/api/datasets/{ds['id']}/versions").json()["items"]
        assert len(versions) == 2
        assert client.get(f"/api/dataset-versions/{v2['id']}").status_code == 200
        assert client.post(f"/api/dataset-versions/{v2['id']}/validate", json={"target_column": "label"}).status_code == 200

        # 5. Reproducible group & stratified split + approval
        split_res = client.post(
            f"/api/dataset-versions/{v2['id']}/splits",
            json={
                "name": "speaker_grouped_v2",
                "strategy": "stratified",
                "random_seed": 42,
                "stratification_column": "label",
            },
        )
        assert split_res.status_code == 200
        split = split_res.json()
        assert split["leakage_check_passed"] is True
        assert split["status"] == "proposed"

        assert len(client.get(f"/api/dataset-versions/{v2['id']}/splits").json()["items"]) == 1

        app_res = client.post(f"/api/dataset-splits/{split['id']}/approve")
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"

        # 6. Methodology compatibility check + explicit approval linking (never mutates methodology!)
        compat_no_approve = client.post(
            f"/api/methodologies/{meth1_id}/datasets/{v2['id']}/compatibility",
            json={"link_if_compatible": True, "researcher_approved": False},
        )
        assert compat_no_approve.status_code == 422

        compat_ok = client.post(
            f"/api/methodologies/{meth1_id}/datasets/{v2['id']}/compatibility",
            json={"link_if_compatible": True, "researcher_approved": True},
        )
        assert compat_ok.status_code == 200
        compat_body = compat_ok.json()
        assert compat_body["methodology_modified"] is False
        assert compat_body["compatibility_status"] in {"compatible", "compatible_with_warnings"}
        assert compat_body["link"]["researcher_approved"] is True

        # 7. Retention guard prevents accidental deletion once an approved split/link exists (409)
        del_blocked = client.delete(f"/api/datasets/{ds['id']}")
        assert del_blocked.status_code == 409

        # 8. Cross-user access rejection (forged X-Client-Id ignored!)
        active_user["id"] = "owner-2"
        assert client.get(f"/api/projects/{proj1_id}/datasets", headers={"X-Client-Id": "owner-1"}).status_code == 404
        assert client.get(f"/api/datasets/{ds['id']}").status_code == 404
        assert client.get(f"/api/dataset-versions/{v2['id']}").status_code == 404
        assert client.post(f"/api/dataset-splits/{split['id']}/approve").status_code == 404
        assert client.delete(f"/api/datasets/{ds['id']}", params={"force": "true"}).status_code == 404

        # 9. Upload size limit returns HTTP 413 cleanly
        active_user["id"] = "owner-1"
        oversized = b"x" * (1024 * 1024 + 10)
        too_big = client.post(
            f"/api/projects/{proj1_id}/datasets",
            data={"name": "Too Large"},
            files={"file": ("huge.txt", oversized, "text/plain")},
        )
        assert too_big.status_code == 413
    finally:
        app.dependency_overrides.clear()
