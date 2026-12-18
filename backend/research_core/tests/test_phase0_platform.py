"""Phase 0 unit tests for centralized configuration, storage boundaries, ownership, domain plugins, and entity contracts."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from adapters.storage.local_stores import (
    LocalDatasetStore,
    LocalExperimentArtifactStore,
    LocalModelArtifactStore,
    LocalResearchDocumentStore,
)
from research_core.config import PlatformSettings, get_settings
from research_core.domains import (
    DomainPluginRegistry,
    GeneralResearchDomainPlugin,
    MachineLearningDomainPlugin,
    create_default_domain_registry,
)
from research_core.exceptions import DocumentValidationError, ResearchInputValidationError
from research_core.ownership import (
    OwnershipContext,
    OwnershipViolationError,
    ResourceOwnershipRecord,
    SandboxBoundaryError,
    assert_execution_sandbox_boundary,
    authorize_resource_access,
)
from research_core.schemas.platform_entities import (
    DatasetRecord,
    ExperimentArtifactRecord,
    ExperimentRunRecord,
    HypothesisRecord,
    ManuscriptDraftRecord,
    ModelDesignRecord,
    SolutionDesignRecord,
)
from research_core.storage.base import StorageSecurityError


def test_platform_settings_preserves_env_vars_and_redacts_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "5")
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "json")
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path / "papers"))
    monkeypatch.setenv("TOPICDOC_DATASETS_DIR", str(tmp_path / "datasets"))
    monkeypatch.setenv("TOPICDOC_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("TOPICDOC_ARTIFACTS_DIR", str(tmp_path / "artifacts"))

    settings = get_settings(reload=True)
    assert settings.llm.gemini_api_key == "super-secret-gemini-key"
    assert settings.llm.gemini_model == "gemini-3.8-flash"
    assert settings.llm.max_retries == 5
    assert settings.storage.repository_backend == "json"
    assert settings.storage.workspace_documents_dir == (tmp_path / "papers").resolve()
    assert settings.storage.datasets_dir == (tmp_path / "datasets").resolve()
    assert settings.storage.models_dir == (tmp_path / "models").resolve()
    assert settings.storage.experiment_artifacts_dir == (tmp_path / "artifacts").resolve()
    assert settings.sandbox.enabled is False
    assert settings.sandbox.network_access is False

    summary = settings.safe_summary()
    assert summary["llm"]["api_key_configured"] is True
    assert "super-secret-gemini-key" not in str(summary)

    # Restore cached state cleanly for subsequent tests
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    get_settings(reload=True)


def test_platform_settings_rejects_invalid_repository_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "sqlite_invalid")
    with pytest.raises(ValueError, match="RESEARCH_REPOSITORY_BACKEND"):
        PlatformSettings.from_env()


def test_local_storage_isolates_documents_datasets_models_and_artifacts(tmp_path: Path) -> None:
    doc_store = LocalResearchDocumentStore(tmp_path / "documents")
    dataset_store = LocalDatasetStore(tmp_path / "datasets")
    model_store = LocalModelArtifactStore(tmp_path / "models")
    artifact_store = LocalExperimentArtifactStore(tmp_path / "artifacts")

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n%%EOF"
    doc_ref = doc_store.store_document(
        owner_id="user-1",
        project_id="proj-1",
        document_id="doc-1",
        filename="paper.pdf",
        content=pdf_bytes,
    )
    assert doc_store.get_document(doc_ref) == pdf_bytes

    ds_ref = dataset_store.store_dataset_file(
        owner_id="user-1",
        project_id="proj-1",
        dataset_id="ds-1",
        filename="train.csv",
        content=b"x,y\n1,2\n",
        content_type="text/csv",
    )
    assert dataset_store.get_dataset_bytes(ds_ref) == b"x,y\n1,2\n"

    model_ref = model_store.store_model_artifact(
        owner_id="user-1",
        project_id="proj-1",
        model_id="mdl-1",
        filename="weights.bin",
        content=b"\x01\x02\x03\x04",
    )
    assert model_store.get_model_artifact(model_ref) == b"\x01\x02\x03\x04"

    art_ref_1 = artifact_store.store_artifact(
        owner_id="user-1",
        project_id="proj-1",
        experiment_id="exp-1",
        filename="metrics.json",
        content=b'{"accuracy": 0.91}',
        content_type="application/json",
    )
    artifact_store.store_artifact(
        owner_id="user-1",
        project_id="proj-1",
        experiment_id="exp-2",
        filename="metrics.json",
        content=b'{"accuracy": 0.85}',
        content_type="application/json",
    )
    assert len(artifact_store.list_artifacts(owner_id="user-1", project_id="proj-1")) == 2
    exp1_refs = artifact_store.list_artifacts(owner_id="user-1", project_id="proj-1", experiment_id="exp-1")
    assert len(exp1_refs) == 1
    assert exp1_refs[0].object_id == "exp-1"

    # Cross-store kind mismatch must fail
    with pytest.raises(StorageSecurityError, match="kind mismatch"):
        model_store.get_model_artifact(ds_ref)
    with pytest.raises(StorageSecurityError, match="kind mismatch"):
        doc_store.get_document(art_ref_1)

    assert doc_store.delete_document(doc_ref) is True
    assert dataset_store.delete_dataset_file(ds_ref) is True
    assert model_store.delete_model_artifact(model_ref) is True
    assert artifact_store.delete_artifact(art_ref_1) is True


def test_local_storage_rejects_traversal_tampering_and_invalid_pdfs(tmp_path: Path) -> None:
    doc_store = LocalResearchDocumentStore(tmp_path / "documents")
    dataset_store = LocalDatasetStore(tmp_path / "datasets")

    with pytest.raises(DocumentValidationError, match="PDF"):
        doc_store.store_document(
            owner_id="user-1",
            project_id="proj-1",
            document_id="doc-1",
            filename="notes.txt",
            content=b"%PDF-1.4 valid header wrong extension",
        )

    with pytest.raises(DocumentValidationError, match="PDF header"):
        doc_store.store_document(
            owner_id="user-1",
            project_id="proj-1",
            document_id="doc-1",
            filename="fake.pdf",
            content=b"not actually a pdf",
        )

    with pytest.raises(StorageSecurityError):
        dataset_store.store_dataset_file(
            owner_id="../escape",
            project_id="proj-1",
            dataset_id="ds-1",
            filename="train.csv",
            content=b"a,b\n1,2\n",
        )

    with pytest.raises(StorageSecurityError):
        dataset_store.store_dataset_file(
            owner_id="user-1",
            project_id="proj-1",
            dataset_id="ds-1",
            filename="..\\evil.csv",
            content=b"a,b\n1,2\n",
        )

    ref = dataset_store.store_dataset_file(
        owner_id="user-1",
        project_id="proj-1",
        dataset_id="ds-1",
        filename="train.csv",
        content=b"a,b\n1,2\n",
    )
    stored_path = (tmp_path / "datasets" / ref.relative_path).resolve()
    stored_path.write_bytes(b"tampered")
    with pytest.raises(StorageSecurityError, match="SHA-256"):
        dataset_store.get_dataset_bytes(ref)


def test_ownership_boundaries_across_general_project_and_selected_scopes() -> None:
    general_ctx = OwnershipContext(owner_id="user-1", scope="general")
    project_ctx = OwnershipContext(owner_id="user-1", project_id="proj-1", scope="project")
    selected_ctx = OwnershipContext(
        owner_id="user-1",
        project_id="proj-1",
        scope="selected",
        authorized_paper_ids=("paper-a",),
        authorized_dataset_ids=("ds-a",),
        authorized_model_ids=("mdl-a",),
    )

    conv_general = ResourceOwnershipRecord("conv-1", "conversation", owner_id="user-1", project_id=None)
    paper_a = ResourceOwnershipRecord("paper-a", "document", owner_id="user-1", project_id="proj-1")
    paper_b = ResourceOwnershipRecord("paper-b", "document", owner_id="user-1", project_id="proj-1")
    ds_a = ResourceOwnershipRecord("ds-a", "dataset", owner_id="user-1", project_id="proj-1")
    ds_b = ResourceOwnershipRecord("ds-b", "dataset", owner_id="user-1", project_id="proj-1")
    other_owner = ResourceOwnershipRecord("paper-a", "document", owner_id="user-2", project_id="proj-1")
    other_project = ResourceOwnershipRecord("paper-c", "document", owner_id="user-1", project_id="proj-2")

    authorize_resource_access(general_ctx, conv_general)
    with pytest.raises(OwnershipViolationError, match="General scope"):
        authorize_resource_access(general_ctx, paper_a)
    with pytest.raises(OwnershipViolationError, match="General scope"):
        authorize_resource_access(general_ctx, ds_a)

    authorize_resource_access(project_ctx, paper_a)
    authorize_resource_access(project_ctx, ds_b)
    with pytest.raises(OwnershipViolationError, match="Project mismatch"):
        authorize_resource_access(project_ctx, other_project)
    with pytest.raises(OwnershipViolationError, match="Owner mismatch"):
        authorize_resource_access(project_ctx, other_owner)

    authorize_resource_access(selected_ctx, paper_a)
    authorize_resource_access(selected_ctx, ds_a)
    with pytest.raises(OwnershipViolationError, match="not authorized in selected scope"):
        authorize_resource_access(selected_ctx, paper_b)
    with pytest.raises(OwnershipViolationError, match="not authorized in selected scope"):
        authorize_resource_access(selected_ctx, ds_b)


def test_sandbox_boundary_blocks_secrets_and_host_mounts() -> None:
    assert_execution_sandbox_boundary(
        env={"PYTHONUNBUFFERED": "1", "OMP_NUM_THREADS": "2"},
        mounts=["/workspace/inputs", "/workspace/outputs"],
    )

    for forbidden_env in (
        {"GEMINI_API_KEY": "secret"},
        {"DATABASE_URL": "postgresql://..."},
        {"CUSTOM_SERVICE_TOKEN": "tok"},
    ):
        with pytest.raises(SandboxBoundaryError):
            assert_execution_sandbox_boundary(env=forbidden_env)

    for forbidden_mount in ("/var/run/docker.sock", "/", "C:\\", "/etc", "/workspace/../secrets"):
        with pytest.raises(SandboxBoundaryError):
            assert_execution_sandbox_boundary(mounts=[forbidden_mount])


def test_domain_plugins_support_custom_hybrid_and_justified_pretrained() -> None:
    registry = create_default_domain_registry()
    domains = {desc.domain_id: desc for desc in registry.list_domains()}
    assert {"general", "ml_research"}.issubset(domains)

    ml_plugin = registry.require("ml_research")
    assert isinstance(ml_plugin, MachineLearningDomainPlugin)
    descriptor = ml_plugin.descriptor()
    assert descriptor.default_model_strategy == "custom_from_scratch"

    strategies = {item.strategy: item for item in ml_plugin.model_strategy_guidance()}
    assert set(strategies) == {"custom_from_scratch", "hybrid_architecture", "pretrained_adaptation"}
    assert strategies["custom_from_scratch"].requires_justification is False
    assert strategies["hybrid_architecture"].requires_justification is False
    assert strategies["pretrained_adaptation"].requires_justification is True

    assert ml_plugin.validate_dataset_metadata({"format": "parquet"}) == []
    assert ml_plugin.validate_dataset_metadata({}) != []
    assert ml_plugin.validate_dataset_metadata({"format": "unsupported_fmt"}) != []

    with pytest.raises(ResearchInputValidationError, match="Unknown research domain"):
        registry.require("nonexistent")

    dup_registry = DomainPluginRegistry([GeneralResearchDomainPlugin()])
    with pytest.raises(ResearchInputValidationError, match="already registered"):
        dup_registry.register(GeneralResearchDomainPlugin())


def test_platform_entity_contracts_enforce_pretrained_justification_and_external_uris() -> None:
    digest = hashlib.sha256(b"dataset-bytes").hexdigest()
    hypothesis = HypothesisRecord(
        id="hyp-1",
        owner_id="user-1",
        project_id="proj-1",
        domain_id="ml_research",
        statement="Sparse structured attention reduces memory overhead on long sequences.",
    )
    assert hypothesis.domain_id == "ml_research"

    custom_design = SolutionDesignRecord(
        id="sol-1",
        owner_id="user-1",
        project_id="proj-1",
        hypothesis_id="hyp-1",
        model_strategy="custom_from_scratch",
        architecture_summary="Custom block-sparse state-space encoder.",
    )
    assert custom_design.model_strategy == "custom_from_scratch"

    with pytest.raises(ValueError, match="pretrained_adaptation"):
        SolutionDesignRecord(
            id="sol-2",
            owner_id="user-1",
            project_id="proj-1",
            hypothesis_id="hyp-1",
            model_strategy="pretrained_adaptation",
            architecture_summary="Adapt existing backbone",
            justification="   ",
        )

    justified_pretrained = SolutionDesignRecord(
        id="sol-3",
        owner_id="user-1",
        project_id="proj-1",
        hypothesis_id="hyp-1",
        model_strategy="pretrained_adaptation",
        architecture_summary="Adapt pretrained encoder with custom sparse block",
        justification="Empirical ablation against scratch baseline on scarce labeled data.",
    )
    assert justified_pretrained.model_strategy == "pretrained_adaptation"

    dataset = DatasetRecord(
        id="ds-1",
        owner_id="user-1",
        project_id="proj-1",
        name="LongBench-Tabular",
        format_name="parquet",
        storage_uri="local://dataset/user-1/proj-1/ds-1/data.parquet",
        sha256=digest,
        size_bytes=1024,
    )
    model = ModelDesignRecord(
        id="mdl-1",
        owner_id="user-1",
        project_id="proj-1",
        solution_design_id="sol-1",
        name="CustomSparseNet",
        strategy="custom_from_scratch",
        entrypoint_path="models/custom_sparse.py",
    )
    run = ExperimentRunRecord(
        id="exp-1",
        owner_id="user-1",
        project_id="proj-1",
        model_id=model.id,
        dataset_id=dataset.id,
        metrics={"accuracy": 0.92},
    )
    artifact = ExperimentArtifactRecord(
        id="art-1",
        owner_id="user-1",
        project_id="proj-1",
        experiment_run_id=run.id,
        artifact_type="metrics_json",
        filename="metrics.json",
        storage_uri="local://experiment_artifact/user-1/proj-1/exp-1/metrics.json",
        sha256=digest,
        size_bytes=128,
    )
    manuscript = ManuscriptDraftRecord(
        id="ms-1",
        owner_id="user-1",
        project_id="proj-1",
        title="Sparse Structured Attention for Long Sequences",
        cited_paper_ids=["paper-1"],
        cited_experiment_ids=[run.id],
    )
    assert artifact.experiment_run_id == run.id
    assert manuscript.status == "draft"
