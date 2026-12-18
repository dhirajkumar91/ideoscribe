"""Phase 2 tests for Research Environment Manager (detection, validation, monitoring, DB, migration, API)."""

from __future__ import annotations

import subprocess
import sys
import types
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

# Enable SQLite compilation of existing PG-only column types on referenced ResearchProject table in tests.
@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


import api.routes.environments as env_routes
from adapters.persistence.postgres_environment import PostgresEnvironmentRepository
from auth.dependencies import get_current_user
from database.models.research_environment import ResearchEnvironment
from database.models.research_workspace import ResearchProject
from execution.environments.environment_detector import detect_machine
from execution.environments.environment_service import ResearchEnvironmentService
from execution.environments.environment_validator import validate_environment_config
from execution.environments.framework_detector import detect_frameworks
from execution.environments.gpu_detector import detect_gpus
from execution.environments.python_detector import check_package_compatibility, detect_python_environment
from execution.environments.storage_detector import default_storage_paths, inspect_storage_configuration
from execution.monitoring.resource_monitor import snapshot_resources
from main import app
from research_core.exceptions import ResearchInputValidationError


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

    ResearchProject.__table__.create(engine, checkfirst=True)
    ResearchEnvironment.__table__.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_project(session_factory: Any, *, owner_id: str, external_id: str, name: str) -> str:
    with session_factory() as session:
        with session.begin():
            project = ResearchProject(
                id=uuid.uuid4(),
                owner_id=owner_id,
                external_id=external_id,
                name=name,
                description="Env test project",
            )
            session.add(project)
            session.flush()
            return str(project.id)


def test_machine_and_resource_snapshot_cpu_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    machine = detect_machine(tmp_path)
    assert machine["os_name"]
    assert machine["logical_cores"] >= 1
    assert machine["total_ram_bytes"] > 0
    assert machine["disk_total_bytes"] > 0
    assert machine["python_version"]

    monkeypatch.setattr(
        "execution.monitoring.resource_monitor.detect_gpus",
        lambda: {"nvidia_gpu_detected": False, "gpus": []},
    )
    snap = snapshot_resources(tmp_path)
    assert snap["ram_total_bytes"] > 0
    assert snap["disk_total_bytes"] > 0
    assert snap["gpu_available"] is False
    assert snap["gpus"] == []


def test_gpu_detector_cpu_fallback_nvidia_without_cuda_and_mocked_multi_gpu() -> None:
    # 1. No NVIDIA hardware, no PyTorch
    cpu_only = detect_gpus(
        which_fn=lambda _cmd: None,
        find_spec_fn=lambda _name: None,
    )
    assert cpu_only["nvidia_gpu_detected"] is False
    assert cpu_only["cuda_available"] is False
    assert cpu_only["cpu_fallback_available"] is True
    assert cpu_only["recommended_device"] == "cpu"

    # 2. NVIDIA GPU reported by nvidia-smi, but NO nvcc and NO PyTorch CUDA -> do NOT assume CUDA works!
    def _mock_smi_no_nvcc(cmd: list[str], **_kwargs: Any):
        if "nvidia-smi" in cmd[0]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="0, NVIDIA RTX 4090, 24564, 23000, 1564, 5, 555.85\n",
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not found")

    gpu_without_cuda = detect_gpus(
        which_fn=lambda name: f"/usr/bin/{name}" if name == "nvidia-smi" else None,
        run_fn=_mock_smi_no_nvcc,
        find_spec_fn=lambda _name: None,
    )
    assert gpu_without_cuda["nvidia_gpu_detected"] is True
    assert gpu_without_cuda["gpu_count"] == 1
    assert gpu_without_cuda["gpus"][0]["model"] == "NVIDIA RTX 4090"
    assert gpu_without_cuda["gpus"][0]["total_vram_mb"] == 24564.0
    assert gpu_without_cuda["cuda_available"] is False
    assert gpu_without_cuda["recommended_device"] == "cpu"

    # 3. NVIDIA GPU + nvcc runtime detected (still independent of PyTorch!)
    def _mock_smi_with_nvcc(cmd: list[str], **_kwargs: Any):
        if "nvidia-smi" in cmd[0]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="0, NVIDIA A100-SXM4-80GB, 81920, 80000, 1920, 12, 550.54\n",
                stderr="",
            )
        if "nvcc" in cmd[0]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="nvcc: NVIDIA (R) Cuda compiler driver\nCuda compilation tools, release 12.4, V12.4.131\n",
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    gpu_with_cuda = detect_gpus(
        which_fn=lambda name: f"/usr/bin/{name}" if name in {"nvidia-smi", "nvcc"} else None,
        run_fn=_mock_smi_with_nvcc,
        find_spec_fn=lambda _name: None,
    )
    assert gpu_with_cuda["cuda_available"] is True
    assert gpu_with_cuda["cuda_runtime_version"] == "12.4.131"
    assert gpu_with_cuda["recommended_device"] == "cuda"


def test_python_and_framework_detection_including_missing_and_mocked_versions() -> None:
    compat = check_package_compatibility(
        {"numpy": ">=2.0", "missingpkg": ">=1.0", "oldpkg": ">=2.0"},
        {"numpy": "2.5.4", "oldpkg": "1.2.0"},
    )
    assert len(compat["satisfied"]) == 1
    assert compat["missing"] == ["missingpkg>=1.0"]
    assert compat["incompatible"][0]["package"] == "oldpkg"

    py_info = detect_python_environment(
        required_packages={"numpy": ">=1.0"},
        which_fn=lambda _cmd: None,
        packages_provider=lambda: {"numpy": "2.5.4"},
    )
    assert py_info["current_version"]
    assert py_info["compatibility"]["satisfied"][0]["package"] == "numpy"

    # Missing tensorflow & jax must report cleanly as unavailable while mocked torch reports CUDA details
    fake_torch = types.SimpleNamespace(
        __version__="2.6.0+cu124",
        version=types.SimpleNamespace(cuda="12.4"),
        cuda=types.SimpleNamespace(
            is_available=lambda: True,
            device_count=lambda: 1,
            get_device_name=lambda _idx: "NVIDIA RTX 4090",
        ),
    )
    frameworks = detect_frameworks(
        find_spec_fn=lambda pkg: object() if pkg == "torch" else None,
        import_fn=lambda pkg: fake_torch if pkg == "torch" else None,
        version_fn=lambda pkg: "2.6.0+cu124" if pkg == "torch" else "",
    )
    assert frameworks["torch"]["installed"] is True
    assert frameworks["torch"]["cuda_available"] is True
    assert frameworks["torch"]["devices"] == ["NVIDIA RTX 4090", "cpu"]
    assert frameworks["tensorflow"]["installed"] is False
    assert frameworks["tensorflow"]["status"] == "unavailable"
    assert frameworks["jax"]["installed"] is False
    assert frameworks["jax"]["status"] == "unavailable"


def test_storage_validation_traversal_isolation_and_disk_threshold(tmp_path: Path) -> None:
    proj1_paths = default_storage_paths(
        project_id="proj-a",
        overrides={
            "research_storage_root": str(tmp_path),
            "project_storage": str(tmp_path / "projects" / "proj-a"),
            "dataset_storage": str(tmp_path / "datasets" / "proj-a" / "raw"),
            "processed_datasets": str(tmp_path / "datasets" / "proj-a" / "processed"),
            "model_source_code": str(tmp_path / "models" / "proj-a" / "src"),
            "model_cache": str(tmp_path / "models" / "proj-a" / "cache"),
            "checkpoints": str(tmp_path / "models" / "proj-a" / "checkpoints"),
            "experiment_logs": str(tmp_path / "artifacts" / "proj-a" / "logs"),
            "experiment_artifacts": str(tmp_path / "artifacts" / "proj-a" / "out"),
            "manuscripts": str(tmp_path / "manuscripts" / "proj-a"),
        },
    )
    (tmp_path / "datasets" / "proj-a" / "raw").mkdir(parents=True, exist_ok=True)
    good_storage = inspect_storage_configuration(
        proj1_paths,
        project_id="proj-a",
        other_project_roots=[str(tmp_path / "datasets" / "proj-b")],
    )
    assert good_storage["isolated"] is True
    assert good_storage["paths"]["dataset_storage"]["writable"] is True

    # Overlapping another project's root fails isolation
    overlap_storage = inspect_storage_configuration(
        proj1_paths,
        project_id="proj-a",
        other_project_roots=[str(tmp_path / "datasets" / "proj-a" / "raw")],
    )
    assert overlap_storage["isolated"] is False

    # Traversal attempt rejected
    bad_paths = {**proj1_paths, "dataset_storage": "../escape"}
    bad_storage = inspect_storage_configuration(bad_paths, project_id="proj-a")
    assert bad_storage["paths"]["dataset_storage"]["safe"] is False

    # Validator: valid CPU-only config passes, while missing framework / GPU unavailable / insufficient disk produce errors
    cpu_validation = validate_environment_config(
        machine={"logical_cores": 8, "disk_available_bytes": 50 * (1024 ** 3), "python_version": "3.13.0"},
        python_env={"current_version": "3.13.0", "is_virtualenv": True, "virtualenv_name": ".venv"},
        frameworks={"torch": {"installed": False}, "tensorflow": {"installed": False}, "jax": {"installed": False}},
        gpu={"nvidia_gpu_detected": False, "cuda_available": False},
        storage=good_storage,
        requested_device="cpu",
        min_disk_gb=2.0,
    )
    assert cpu_validation["valid"] is True

    bad_validation = validate_environment_config(
        machine={"logical_cores": 8, "disk_available_bytes": 100, "python_version": "3.13.0"},
        python_env={"current_version": "3.13.0", "is_virtualenv": False, "compatibility": {"satisfied": [], "missing": ["torch"], "incompatible": []}},
        frameworks={"torch": {"installed": False}},
        gpu={"nvidia_gpu_detected": False, "cuda_available": False},
        storage=bad_storage,
        requested_framework="pytorch",
        requested_device="cuda",
        min_disk_gb=999999.0,
        required_packages=["torch"],
    )
    codes = {err["code"] for err in bad_validation["errors"]}
    assert bad_validation["valid"] is False
    assert {
        "missing_dependencies",
        "framework_missing",
        "requested_gpu_unavailable",
        "unsafe_storage_path",
        "insufficient_disk_space",
    }.issubset(codes)


def test_alembic_migration_e1f4a9c28b02_generates_research_environments_ddl() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "d8e2c4f19a01:head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CREATE TABLE research_environments" in proc.stdout


def test_environment_api_crud_validation_secrets_block_and_ownership(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    session_factory = _sqlite_session_factory()
    proj1 = _seed_project(session_factory, owner_id="user-1", external_id="p1", name="Project One")
    repo = PostgresEnvironmentRepository(session_factory=session_factory)

    def _service_factory() -> ResearchEnvironmentService:
        return ResearchEnvironmentService(
            repo,
            machine_detector=lambda _p: {
                "os_name": "Windows",
                "os_version": "11",
                "os_release": "11",
                "architecture": "AMD64",
                "cpu_model": "Test CPU",
                "physical_cores": 4,
                "logical_cores": 8,
                "total_ram_bytes": 16 * (1024 ** 3),
                "available_ram_bytes": 10 * (1024 ** 3),
                "disk_path_checked": str(tmp_path),
                "disk_total_bytes": 200 * (1024 ** 3),
                "disk_available_bytes": 100 * (1024 ** 3),
                "python_executable": sys.executable,
                "python_version": "3.13.0",
            },
            python_detector=lambda **_kw: {
                "current_executable": sys.executable,
                "current_version": "3.13.0",
                "is_virtualenv": True,
                "virtualenv_name": ".venv",
                "interpreters": [],
                "installed_package_count": 10,
                "key_packages": {"numpy": "2.5.4"},
                "compatibility": {"satisfied": [], "missing": [], "incompatible": []},
            },
            gpu_detector=lambda: {
                "nvidia_gpu_detected": False,
                "gpu_count": 0,
                "gpus": [],
                "driver_version": None,
                "cuda_runtime_version": None,
                "cuda_version": None,
                "cuda_available": False,
                "pytorch_cuda": {"torch_installed": False, "cuda_available": False},
                "cpu_fallback_available": True,
                "recommended_device": "cpu",
            },
            framework_detector=lambda **_kw: {
                "torch": {"name": "torch", "installed": False, "status": "unavailable", "version": None, "cuda_available": False, "devices": []},
                "tensorflow": {"name": "tensorflow", "installed": False, "status": "unavailable", "version": None, "cuda_available": False, "devices": []},
                "jax": {"name": "jax", "installed": False, "status": "unavailable", "version": None, "cuda_available": False, "devices": []},
            },
            resource_snapshot_fn=lambda _p: {"cpu_usage_percent": 12.5, "ram_usage_percent": 40.0, "gpu_available": False, "gpus": []},
        )

    active_user = {"id": "user-1"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path / "ResearchPapers"))
    monkeypatch.setenv("TOPICDOC_DATASETS_DIR", str(tmp_path / "Datasets"))
    monkeypatch.setenv("TOPICDOC_MODELS_DIR", str(tmp_path / "Models"))
    monkeypatch.setenv("TOPICDOC_ARTIFACTS_DIR", str(tmp_path / "ExperimentArtifacts"))
    monkeypatch.setattr(env_routes, "_repository", lambda: repo)
    monkeypatch.setattr(env_routes, "_service", _service_factory)

    try:
        client = TestClient(app)

        # 1. Detect endpoint returns machine, python, frameworks, gpu, storage, validation, recommended_setup
        detect_res = client.post(
            "/api/environments/detect",
            json={"project_id": proj1, "requested_device": "cpu"},
        )
        assert detect_res.status_code == 200
        detected = detect_res.json()
        assert detected["validation"]["valid"] is True
        assert detected["recommended_setup"]["recommended_device"] == "cpu"

        # 2. Reject storing credentials/secrets in environment_config
        secret_res = client.post(
            "/api/environments",
            json={
                "environment_name": "Secret Leak Attempt",
                "project_id": proj1,
                "device_type": "cpu",
                "environment_config": {"GEMINI_API_KEY": "secret"},
            },
        )
        assert secret_res.status_code == 422

        # 3. Create valid CPU-only environment
        create_res = client.post(
            "/api/environments",
            json={
                "environment_name": "Local CPU Env",
                "project_id": proj1,
                "device_type": "cpu",
                "environment_config": {"num_workers": 4},
            },
        )
        assert create_res.status_code == 200
        env_obj = create_res.json()
        assert env_obj["validation_status"] in {"valid", "valid_with_warnings"}
        assert env_obj["device_type"] == "cpu"

        # 4. List, Get, Update, Validate
        list_res = client.get("/api/environments", params={"project_id": proj1})
        assert list_res.status_code == 200
        assert len(list_res.json()["items"]) == 1

        get_res = client.get(f"/api/environments/{env_obj['id']}")
        assert get_res.status_code == 200

        # Updating to require missing PyTorch marks validation_status invalid
        patch_res = client.patch(
            f"/api/environments/{env_obj['id']}",
            json={"environment_name": "Needs PyTorch", "framework": "pytorch"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["validation_status"] == "invalid"

        val_res = client.post(f"/api/environments/{env_obj['id']}/validate")
        assert val_res.status_code == 200
        assert val_res.json()["validation_status"] == "invalid"

        # 5. Cross-user ownership enforcement (even with forged X-Client-Id!)
        active_user["id"] = "user-2"
        assert client.get(f"/api/environments/{env_obj['id']}", headers={"X-Client-Id": "user-1"}).status_code == 404
        assert client.patch(f"/api/environments/{env_obj['id']}", json={"environment_name": "Hijack"}).status_code == 404
        assert client.post(f"/api/environments/{env_obj['id']}/deactivate").status_code == 404

        # 6. Owner deactivates environment cleanly
        active_user["id"] = "user-1"
        deact_res = client.post(f"/api/environments/{env_obj['id']}/deactivate")
        assert deact_res.status_code == 200
        assert deact_res.json()["is_active"] is False
        assert client.get("/api/environments").json()["items"] == []
        assert len(client.get("/api/environments", params={"include_inactive": True}).json()["items"]) == 1
    finally:
        app.dependency_overrides.clear()
