"""Safe local-filesystem implementations of Research Core storage contracts."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from research_core.exceptions import DocumentValidationError
from research_core.storage.base import (
    ArtifactKind,
    DatasetStore,
    ExperimentArtifactStore,
    ModelArtifactStore,
    ObjectStorageBackend,
    ResearchDocumentStore,
    StorageSecurityError,
    StoredObjectRef,
)

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,199}$")


def _validate_segment(value: str, label: str) -> str:
    cleaned = str(value or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
        or not _SAFE_SEGMENT.match(cleaned)
    ):
        raise StorageSecurityError(f"Invalid {label} identifier for storage path.")
    return cleaned


def _validate_filename(filename: str) -> str:
    raw = str(filename or "").strip()
    if (
        not raw
        or ".." in raw
        or "/" in raw
        or "\\" in raw
        or "\x00" in raw
        or not _SAFE_FILENAME.match(raw)
    ):
        raise StorageSecurityError("Invalid filename for storage.")
    return raw


class LocalObjectStorageBackend(ObjectStorageBackend):
    """Atomic, path-traversal-safe local object store for one artifact kind."""

    def __init__(self, root: Path, kind: ArtifactKind, *, max_bytes: int = 500 * 1024 * 1024) -> None:
        self._root = Path(root).expanduser().resolve()
        self._kind = kind
        self._max_bytes = max(1, int(max_bytes))

    @property
    def kind(self) -> ArtifactKind:
        return self._kind

    @property
    def root(self) -> Path:
        return self._root

    def _safe_target(self, owner_id: str, project_id: str, object_id: str, filename: str) -> tuple[Path, str]:
        owner_seg = _validate_segment(owner_id, "owner_id")
        project_seg = _validate_segment(project_id, "project_id")
        object_seg = _validate_segment(object_id, "object_id")
        file_seg = _validate_filename(filename)

        relative = Path(owner_seg) / project_seg / object_seg / file_seg
        resolved = (self._root / relative).resolve()
        if not resolved.is_relative_to(self._root):
            raise StorageSecurityError("Resolved storage path escapes storage root.")
        return resolved, relative.as_posix()

    def _resolve_ref(self, ref: StoredObjectRef) -> Path:
        if ref.kind != self._kind:
            raise StorageSecurityError(f"Storage kind mismatch: expected {self._kind}, got {ref.kind}.")
        resolved, _rel = self._safe_target(ref.owner_id, ref.project_id, ref.object_id, ref.filename)
        if resolved.as_posix() != (self._root / ref.relative_path).resolve().as_posix():
            raise StorageSecurityError("StoredObjectRef relative_path does not match validated path.")
        return resolved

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
    ) -> StoredObjectRef:
        if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
            raise DocumentValidationError("Artifact payload must be non-empty bytes.")
        payload = bytes(content)
        if len(payload) > self._max_bytes:
            raise DocumentValidationError(f"Artifact exceeds the configured {self._max_bytes} byte limit.")

        destination, relative_posix = self._safe_target(owner_id, project_id, object_id, filename)
        destination.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(payload).hexdigest()

        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=destination.parent,
                prefix=".part_",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary and temporary.exists():
                temporary.unlink(missing_ok=True)

        return StoredObjectRef(
            object_id=object_id,
            kind=self._kind,
            owner_id=owner_id,
            project_id=project_id,
            relative_path=relative_posix,
            filename=Path(relative_posix).name,
            sha256=digest,
            size_bytes=len(payload),
            storage_uri=f"local://{self._kind}/{relative_posix}",
            content_type=content_type,
            metadata=dict(metadata or {}),
        )

    def get_bytes(self, ref: StoredObjectRef) -> bytes:
        path = self._resolve_ref(ref)
        if not path.is_file():
            raise FileNotFoundError(f"Stored object not found: {ref.relative_path}")
        data = path.read_bytes()
        if ref.sha256 and hashlib.sha256(data).hexdigest() != ref.sha256:
            raise StorageSecurityError("Stored object integrity check failed (SHA-256 mismatch).")
        return data

    def exists(self, ref: StoredObjectRef) -> bool:
        try:
            return self._resolve_ref(ref).is_file()
        except StorageSecurityError:
            return False

    def delete(self, ref: StoredObjectRef) -> bool:
        path = self._resolve_ref(ref)
        if not path.is_file():
            return False
        path.unlink()
        return True

    def list_refs(self, *, owner_id: str, project_id: str) -> list[StoredObjectRef]:
        owner_seg = _validate_segment(owner_id, "owner_id")
        project_seg = _validate_segment(project_id, "project_id")
        base = (self._root / owner_seg / project_seg).resolve()
        if not base.is_relative_to(self._root) or not base.exists():
            return []
        refs: list[StoredObjectRef] = []
        for file_path in sorted(base.rglob("*")):
            if not file_path.is_file() or file_path.name.startswith(".part_"):
                continue
            rel = file_path.relative_to(self._root)
            parts = rel.parts
            if len(parts) != 4:
                continue
            data = file_path.read_bytes()
            refs.append(
                StoredObjectRef(
                    object_id=parts[2],
                    kind=self._kind,
                    owner_id=parts[0],
                    project_id=parts[1],
                    relative_path=rel.as_posix(),
                    filename=parts[3],
                    sha256=hashlib.sha256(data).hexdigest(),
                    size_bytes=len(data),
                    storage_uri=f"local://{self._kind}/{rel.as_posix()}",
                )
            )
        return refs


class LocalResearchDocumentStore(ResearchDocumentStore):
    def __init__(self, root: Path, *, max_bytes: int = 50 * 1024 * 1024) -> None:
        self._backend = LocalObjectStorageBackend(root, "document", max_bytes=max_bytes)

    def store_document(
        self,
        *,
        owner_id: str,
        project_id: str,
        document_id: str,
        filename: str,
        content: bytes,
    ) -> StoredObjectRef:
        if not str(filename).lower().endswith(".pdf"):
            raise DocumentValidationError("Only PDF files are supported.")
        if b"%PDF-" not in content[:1024]:
            raise DocumentValidationError("File does not appear to contain a PDF header.")
        return self._backend.put_bytes(
            owner_id=owner_id,
            project_id=project_id,
            object_id=document_id,
            filename=filename,
            content=content,
            content_type="application/pdf",
        )

    def get_document(self, ref: StoredObjectRef) -> bytes:
        return self._backend.get_bytes(ref)

    def delete_document(self, ref: StoredObjectRef) -> bool:
        return self._backend.delete(ref)


class LocalDatasetStore(DatasetStore):
    def __init__(self, root: Path, *, max_bytes: int = 500 * 1024 * 1024) -> None:
        self._backend = LocalObjectStorageBackend(root, "dataset", max_bytes=max_bytes)

    def store_dataset_file(
        self,
        *,
        owner_id: str,
        project_id: str,
        dataset_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef:
        return self._backend.put_bytes(
            owner_id=owner_id,
            project_id=project_id,
            object_id=dataset_id,
            filename=filename,
            content=content,
            content_type=content_type,
        )

    def get_dataset_bytes(self, ref: StoredObjectRef) -> bytes:
        return self._backend.get_bytes(ref)

    def delete_dataset_file(self, ref: StoredObjectRef) -> bool:
        return self._backend.delete(ref)


class LocalModelArtifactStore(ModelArtifactStore):
    def __init__(self, root: Path, *, max_bytes: int = 2 * 1024 * 1024 * 1024) -> None:
        self._backend = LocalObjectStorageBackend(root, "model_checkpoint", max_bytes=max_bytes)

    def store_model_artifact(
        self,
        *,
        owner_id: str,
        project_id: str,
        model_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef:
        return self._backend.put_bytes(
            owner_id=owner_id,
            project_id=project_id,
            object_id=model_id,
            filename=filename,
            content=content,
            content_type=content_type,
        )

    def get_model_artifact(self, ref: StoredObjectRef) -> bytes:
        return self._backend.get_bytes(ref)

    def delete_model_artifact(self, ref: StoredObjectRef) -> bool:
        return self._backend.delete(ref)


class LocalExperimentArtifactStore(ExperimentArtifactStore):
    def __init__(self, root: Path, *, max_bytes: int = 500 * 1024 * 1024) -> None:
        self._backend = LocalObjectStorageBackend(root, "experiment_artifact", max_bytes=max_bytes)

    def store_artifact(
        self,
        *,
        owner_id: str,
        project_id: str,
        experiment_id: str,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectRef:
        return self._backend.put_bytes(
            owner_id=owner_id,
            project_id=project_id,
            object_id=experiment_id,
            filename=filename,
            content=content,
            content_type=content_type,
        )

    def get_artifact(self, ref: StoredObjectRef) -> bytes:
        return self._backend.get_bytes(ref)

    def list_artifacts(
        self,
        *,
        owner_id: str,
        project_id: str,
        experiment_id: str | None = None,
    ) -> list[StoredObjectRef]:
        refs = self._backend.list_refs(owner_id=owner_id, project_id=project_id)
        if experiment_id is not None:
            return [ref for ref in refs if ref.object_id == experiment_id]
        return refs

    def delete_artifact(self, ref: StoredObjectRef) -> bool:
        return self._backend.delete(ref)
