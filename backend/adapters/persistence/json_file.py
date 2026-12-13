"""Atomic, process-safe JSON repository adapter for standalone hosts."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from research_core.exceptions import RepositoryStorageError
from research_core.schemas.comparison import ComparisonResult, ResearchGapResult
from research_core.schemas.paper_analysis import PaperAnalysisResult
from research_core.repositories.base import AnalysisRepository


RecordType = Literal["paper_analysis", "research_gap", "comparison"]
_SENSITIVE_KEY_PARTS = ("apikey", "accesstoken", "refreshtoken", "secret", "credential", "password", "authorization")
_CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?i)\b[\w-]*(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|credential|password|authorization)\b\s*[:=]\s*[^\s,;]+"
)
_GOOGLE_KEY = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_OPENAI_KEY = re.compile(r"\bsk-[0-9A-Za-z_-]{20,}\b")
_AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


def default_storage_directory() -> Path:
    """Select an OS-standard per-user data directory outside source code."""
    if os.name == "nt":
        root = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return root / "TopicDocFinder" / "ResearchMCP"
    root = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return root / "topicdoc-finder" / "research-mcp"


class StoredRecord(BaseModel):
    id: UUID
    record_type: RecordType
    created_at: datetime
    updated_at: datetime
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    source_analysis_ids: list[str] = Field(default_factory=list)
    data: dict[str, Any]

    @model_validator(mode="after")
    def validate_result_data(self):
        result_models = {
            "paper_analysis": PaperAnalysisResult,
            "research_gap": ResearchGapResult,
            "comparison": ComparisonResult,
        }
        result = result_models[self.record_type].model_validate(self.data)
        if result.metadata.analysis_id != str(self.id):
            raise ValueError("Stored result ID does not match its repository ID")
        return self

    @field_validator("created_at", "updated_at")
    @classmethod
    def require_utc_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Stored timestamps must include a timezone")
        return value.astimezone(timezone.utc)


class StoreState(BaseModel):
    schema_version: Literal[1]
    records: dict[str, StoredRecord]


class JSONFileRepository(AnalysisRepository):
    """Persists all record types in one atomically replaced JSON file.

    A process-local reentrant lock coordinates repository instances in one
    process, while an OS file lock serializes readers and writers across
    processes. IDs are UUIDs and paper-analysis saves are idempotent for the
    same source hash, requested model, and prompt version.
    """

    def __init__(self, directory: str | Path | None = None) -> None:
        self.directory = Path(directory or default_storage_directory()).expanduser().resolve()
        self.store_path = self.directory / "research_records.json"
        self.lock_path = self.directory / "research_records.lock"
        lock_key = os.path.normcase(str(self.store_path))
        with _LOCKS_GUARD:
            self._thread_lock = _PATH_LOCKS.setdefault(lock_key, threading.RLock())

    @contextmanager
    def _locked(self) -> Iterator[None]:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with self._thread_lock, self.lock_path.open("a+b") as lock_file:
                if os.name == "nt":
                    import msvcrt

                    lock_file.seek(0, os.SEEK_END)
                    if lock_file.tell() == 0:
                        lock_file.write(b"0")
                        lock_file.flush()
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        yield
                    finally:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        except RepositoryStorageError:
            raise
        except OSError as exc:
            raise RepositoryStorageError("Could not access the configured JSON repository directory") from exc

    def _read_state(self) -> StoreState:
        if not self.store_path.exists():
            return StoreState(schema_version=1, records={})
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            state = StoreState.model_validate(raw)
            for record_id, record in state.records.items():
                if str(record.id) != record_id:
                    raise ValueError("Record key does not match its UUID")
            return state
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise RepositoryStorageError(
                "The JSON repository is missing valid data or is corrupted; repair or move research_records.json"
            ) from exc

    def _write_state(self, state: StoreState) -> None:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.directory,
                prefix=".research_records_",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(state.model_dump(mode="json"), temporary, ensure_ascii=False, indent=2)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, self.store_path)
        except OSError as exc:
            raise RepositoryStorageError("Could not atomically write the JSON repository") from exc
        finally:
            if temporary_path is not None and temporary_path.exists():
                try:
                    temporary_path.unlink()
                except OSError:
                    pass

    @staticmethod
    def _copy_data(data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise RepositoryStorageError("Repository records must be JSON objects")
        try:
            serializable = json.loads(json.dumps(data, ensure_ascii=False, allow_nan=False))
            return JSONFileRepository._without_credentials(serializable)
        except (TypeError, ValueError) as exc:
            raise RepositoryStorageError("Repository record contains values that cannot be stored as JSON") from exc

    @staticmethod
    def _without_credentials(value: Any) -> Any:
        if isinstance(value, dict):
            cleaned = {}
            for key, item in value.items():
                normalized_key = "".join(char.lower() for char in str(key) if char.isalnum())
                if any(part in normalized_key for part in _SENSITIVE_KEY_PARTS):
                    continue
                cleaned[key] = JSONFileRepository._without_credentials(item)
            return cleaned
        if isinstance(value, list):
            return [JSONFileRepository._without_credentials(item) for item in value]
        if isinstance(value, str):
            value = _CREDENTIAL_ASSIGNMENT.sub("[REDACTED]", value)
            value = _GOOGLE_KEY.sub("[REDACTED]", value)
            value = _OPENAI_KEY.sub("[REDACTED]", value)
            value = _AWS_KEY.sub("[REDACTED]", value)
        return value

    @staticmethod
    def _extract_source_metadata(record_type: RecordType, data: dict[str, Any]) -> dict[str, Any]:
        if record_type == "paper_analysis":
            metadata = data.get("source_metadata", {})
            analysis = data.get("analysis", {})
            return {
                **(metadata if isinstance(metadata, dict) else {}),
                "document_name": data.get("document_name"),
                "paper_title": analysis.get("paper_title") if isinstance(analysis, dict) else None,
            }
        return {
            "prompt_version": data.get("prompt_version", "research-gap-v2" if record_type == "research_gap" else "cross-paper-comparison-v1"),
            "model": (data.get("metadata") or {}).get("requested_model") or ((data.get("metadata") or {}).get("provider") or {}).get("model"),
        }

    @staticmethod
    def _extract_source_ids(data: dict[str, Any]) -> list[str]:
        ids = data.get("source_analysis_ids", [])
        if not isinstance(ids, list):
            return []
        canonical_ids = []
        for value in ids:
            if not value:
                continue
            try:
                canonical_ids.append(str(UUID(str(value))))
            except (ValueError, TypeError, AttributeError) as exc:
                raise RepositoryStorageError("Source analysis relationships must use valid UUID identifiers") from exc
        return list(dict.fromkeys(canonical_ids))

    @staticmethod
    def _paper_dedupe_key(source_metadata: dict[str, Any]) -> str | None:
        source_hash = source_metadata.get("source_sha256")
        requested_model = source_metadata.get("requested_model")
        prompt_version = source_metadata.get("prompt_version")
        if not source_hash or not prompt_version:
            return None
        raw = json.dumps([source_hash, requested_model, prompt_version], separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _save(self, record_type: RecordType, data: dict[str, Any]) -> str:
        copied = self._copy_data(data)
        source_metadata = self._extract_source_metadata(record_type, copied)
        source_analysis_ids = self._extract_source_ids(copied)
        dedupe_key = self._paper_dedupe_key(source_metadata) if record_type == "paper_analysis" else None
        with self._locked():
            state = self._read_state()
            if dedupe_key:
                for existing in state.records.values():
                    if existing.record_type == "paper_analysis" and self._paper_dedupe_key(existing.source_metadata) == dedupe_key:
                        return str(existing.id)

            existing_id = None
            metadata = copied.get("metadata")
            if isinstance(metadata, dict) and metadata.get("analysis_id"):
                try:
                    candidate = str(UUID(str(metadata["analysis_id"])))
                    if candidate in state.records and state.records[candidate].record_type == record_type:
                        existing_id = candidate
                except ValueError:
                    pass
            record_id = existing_id or str(uuid4())
            if isinstance(metadata, dict):
                metadata["analysis_id"] = record_id
            now = datetime.now(timezone.utc)
            previous = state.records.get(record_id)
            try:
                state.records[record_id] = StoredRecord(
                    id=UUID(record_id),
                    record_type=record_type,
                    created_at=previous.created_at if previous else now,
                    updated_at=now,
                    source_metadata=source_metadata,
                    source_analysis_ids=source_analysis_ids,
                    data=copied,
                )
            except ValidationError as exc:
                raise RepositoryStorageError("The analysis result does not match its repository record schema") from exc
            self._write_state(state)
            return record_id

    def _get(self, analysis_id: str, expected_type: RecordType) -> dict[str, Any] | None:
        try:
            canonical_id = str(UUID(str(analysis_id)))
        except (ValueError, TypeError, AttributeError):
            return None
        with self._locked():
            record = self._read_state().records.get(canonical_id)
            if record is None or record.record_type != expected_type:
                return None
            return copy.deepcopy(record.data)

    def save_paper_analysis(self, analysis: dict[str, Any]) -> str:
        return self._save("paper_analysis", analysis)

    def get_paper_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        return self._get(analysis_id, "paper_analysis")

    def save_gap_analysis(self, analysis: dict[str, Any]) -> str:
        return self._save("research_gap", analysis)

    def get_gap_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        return self._get(analysis_id, "research_gap")

    def save_comparison(self, analysis: dict[str, Any]) -> str:
        return self._save("comparison", analysis)

    def get_comparison(self, analysis_id: str) -> dict[str, Any] | None:
        return self._get(analysis_id, "comparison")

    def analysis_exists(self, analysis_id: str) -> bool:
        try:
            canonical_id = str(UUID(str(analysis_id)))
        except (ValueError, TypeError, AttributeError):
            return False
        with self._locked():
            return canonical_id in self._read_state().records

    def find_paper_analysis(self, source_sha256: str, *, model: str | None = None, prompt_version: str | None = None) -> dict[str, Any] | None:
        if not source_sha256 or not prompt_version:
            return None
        target = self._paper_dedupe_key({
            "source_sha256": source_sha256,
            "requested_model": model,
            "prompt_version": prompt_version,
        })
        with self._locked():
            for record in self._read_state().records.values():
                if record.record_type == "paper_analysis" and self._paper_dedupe_key(record.source_metadata) == target:
                    return copy.deepcopy(record.data)
        return None

    def find_gap_analysis(self, source_analysis_ids: list[str], configuration: dict[str, Any], *, model: str | None = None, prompt_version: str = "research-gap-v2") -> dict[str, Any] | None:
        target_ids = sorted(str(value) for value in source_analysis_ids)
        with self._locked():
            records = self._read_state().records.values()
            for record in records:
                if record.record_type != "research_gap":
                    continue
                data = record.data
                provider = (data.get("metadata") or {}).get("provider") or {}
                metadata = data.get("metadata") or {}
                if (sorted(data.get("source_analysis_ids", [])) == target_ids
                    and data.get("configuration_applied", {}) == configuration
                    and (model is None or metadata.get("requested_model") == model or provider.get("model") == model or record.source_metadata.get("model") == model)
                    and record.source_metadata.get("prompt_version", prompt_version) == prompt_version):
                    return copy.deepcopy(data)
        return None

    def find_comparison(self, source_analysis_ids: list[str], *, model: str | None = None, prompt_version: str = "cross-paper-comparison-v1") -> dict[str, Any] | None:
        target_ids = sorted(str(value) for value in source_analysis_ids)
        with self._locked():
            for record in self._read_state().records.values():
                if record.record_type != "comparison":
                    continue
                data = record.data
                provider = (data.get("metadata") or {}).get("provider") or {}
                metadata = data.get("metadata") or {}
                if (sorted(data.get("source_analysis_ids", [])) == target_ids
                    and (model is None or metadata.get("requested_model") == model or provider.get("model") == model or record.source_metadata.get("model") == model)
                    and record.source_metadata.get("prompt_version", "cross-paper-comparison-v1") == prompt_version):
                    return copy.deepcopy(data)
        return None

    def list_paper_analyses(self, *, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        if offset < 0:
            raise ValueError("offset must be zero or greater")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._locked():
            records = [record for record in self._read_state().records.values() if record.record_type == "paper_analysis"]
            records.sort(key=lambda record: (record.created_at, str(record.id)), reverse=True)
            total = len(records)
            page = records[offset:offset + limit]
            return {
                "items": [
                    {
                        "analysis_id": str(record.id),
                        "record_type": record.record_type,
                        "created_at": record.created_at.isoformat().replace("+00:00", "Z"),
                        "updated_at": record.updated_at.isoformat().replace("+00:00", "Z"),
                        "source_metadata": copy.deepcopy(record.source_metadata),
                        "source_analysis_ids": list(record.source_analysis_ids),
                    }
                    for record in page
                ],
                "offset": offset,
                "limit": limit,
                "total": total,
            }
