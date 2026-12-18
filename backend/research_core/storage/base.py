"""Storage contracts separating binary payloads from PostgreSQL metadata.

Binary research PDFs, datasets, model weights/checkpoints, and experiment
artifacts live in external object/filesystem stores. PostgreSQL stores only
metadata, ownership, SHA-256 digests, and ``storage_uri`` / ``relative_path``
references.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from research_core.exceptions import ResearchCoreError

ArtifactKind = Literal["document", "dataset", "model_checkpoint", "experiment_artifact"]


class StorageSecurityError(ResearchCoreError):
    """Raised when a storage key, filename, or path violates isolation boundaries."""


@dataclass(frozen=True)
class StoredObjectRef:
    """Immutable metadata pointer returned by storage adapters for PostgreSQL persistence."""

    object_id: str
    kind: ArtifactKind
    owner_id: str
    project_id: str
    relative_path: str
    filename: str
    sha256: str
    size_bytes: int
    storage_uri: str
    content_type: str = "application/octet-stream"
    metadata: dict[str, Any] = field(default_factory=dict)


class ObjectStorageBackend(ABC):
    """Low-level binary blob store scoped by owner, project, and artifact kind."""

    @property
    @abstractmethod
    def kind(self) -> ArtifactKind: ...

    @abstractmethod
    def put_bytes(
        self,
        *,
        owner_id: str,
        project_id: str,
        object_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
        metadata: dict[str, Any] | None = None,
    ) -> StoredObjectRef: ...

    @abstractmethod
    def get_bytes(self, ref: StoredObjectRef) -> bytes: ...

    @abstractmethod
    def exists(self, ref: StoredObjectRef) -> bool: ...

    @abstractmethod
    def delete(self, ref: StoredObjectRef) -> bool: ...

    @abstractmethod
    def list_refs(self, *, owner_id: str, project_id: str) -> list[StoredObjectRef]: ...


class ResearchDocumentStore(ABC):
    """Contract for uploaded research papers (PDFs) kept separate from datasets and models."""

    @abstractmethod
    def store_document(
        self,
        *,
        owner_id: str,
        project_id: str,
        document_id: str,
        filename: str,
        content: bytes,
    ) -> StoredObjectRef: ...

    @abstractmethod
    def get_document(self, ref: StoredObjectRef) -> bytes: ...

    @abstractmethod
    def delete_document(self, ref: StoredObjectRef) -> bool: ...


class DatasetStore(ABC):
    """Contract for raw/processed datasets, strictly isolated from model stores."""

    @abstractmethod
    def store_dataset_file(
        self,
        *,
        owner_id: str,
        project_id: str,
        dataset_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef: ...

    @abstractmethod
    def get_dataset_bytes(self, ref: StoredObjectRef) -> bytes: ...

    @abstractmethod
    def delete_dataset_file(self, ref: StoredObjectRef) -> bool: ...


class ModelArtifactStore(ABC):
    """Contract for custom/hybrid/pretrained model source snapshots and checkpoints."""

    @abstractmethod
    def store_model_artifact(
        self,
        *,
        owner_id: str,
        project_id: str,
        model_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef: ...

    @abstractmethod
    def get_model_artifact(self, ref: StoredObjectRef) -> bytes: ...

    @abstractmethod
    def delete_model_artifact(self, ref: StoredObjectRef) -> bool: ...


class ExperimentArtifactStore(ABC):
    """Contract for experiment run logs, evaluation metrics, plots, and manuscript exports."""

    @abstractmethod
    def store_artifact(
        self,
        *,
        owner_id: str,
        project_id: str,
        experiment_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef: ...

    @abstractmethod
    def get_artifact(self, ref: StoredObjectRef) -> bytes: ...

    @abstractmethod
    def list_artifacts(self, *, owner_id: str, project_id: str, experiment_id: str | None = None) -> list[StoredObjectRef]: ...

    @abstractmethod
    def delete_artifact(self, ref: StoredObjectRef) -> bool: ...
