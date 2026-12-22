"""PostgreSQL implementation of the research repository contract.

This adapter stores versioned research-core payloads in the existing
``analysis_reports`` table. It does not import HTTP or MCP code.
"""

from __future__ import annotations

import hashlib
import json
import logging
from contextlib import contextmanager
from functools import wraps
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from database.models import AnalysisReport
from database.session import SessionLocal
from research_core.repositories.base import AnalysisRepository
from research_core.schemas.comparison import ComparisonResult, ResearchGapResult
from research_core.schemas.paper_analysis import PaperAnalysisResult
from research_core.exceptions import RepositoryStorageError

logger = logging.getLogger(__name__)


def _payload_with_canonical_id(row: AnalysisReport) -> dict[str, Any]:
    """Return the stored report with its database UUID restored in metadata."""
    payload = json.loads(json.dumps(row.report or {}, ensure_ascii=False, default=str))
    metadata = payload.setdefault("metadata", {})
    if isinstance(metadata, dict):
        metadata["analysis_id"] = str(row.id)
    return payload


def _storage_guard(function):
    @wraps(function)
    def wrapped(self, *args, **kwargs):
        try:
            return function(self, *args, **kwargs)
        except SQLAlchemyError as exc:
            logger.error("PostgreSQL research operation failed operation=%s category=%s",
                         function.__name__, type(exc).__name__)
            raise RepositoryStorageError(
                f"PostgreSQL research storage failed during {function.__name__}"
            ) from exc
    return wrapped


class PostgresResearchRepository(AnalysisRepository):
    _TYPES = {
        "paper_analysis": "paper_analysis",
        "research_gap": "research_gap",
        "comparison": "cross_paper_analysis",
    }

    @contextmanager
    def generation_lock(self, identity: str):
        """Serialize a generation by identity across processes when Redis is down."""
        key = int(hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16], 16)
        if key >= 2**63:
            key -= 2**64
        session = SessionLocal()
        acquired = False
        try:
            try:
                session.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
                session.commit()
                acquired = True
            except SQLAlchemyError as exc:
                logger.error("PostgreSQL research lock failed category=%s", type(exc).__name__)
                raise RepositoryStorageError("PostgreSQL could not coordinate this research operation") from exc
            yield
        finally:
            try:
                if acquired:
                    session.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                    session.commit()
            finally:
                session.close()

    @_storage_guard
    def _save(self, record_type: str, value: dict[str, Any]) -> str:
        payload = json.loads(json.dumps(value, ensure_ascii=False, default=str))
        metadata = payload.get("metadata") or {}
        result_type = self._TYPES[record_type]
        source_hashes = []
        source_metadata = payload.get("source_metadata") or {}
        if source_metadata.get("source_sha256"):
            source_hashes = [source_metadata["source_sha256"]]
        config = payload.get("configuration_applied") or {}
        source_ids = payload.get("source_analysis_ids") or []
        requested_model = metadata.get("requested_model") or (metadata.get("provider") or {}).get("model", "unknown")
        default_versions = {"paper_analysis": "paper-analysis-v1", "research_gap": "research-gap-v2", "comparison": "cross-paper-comparison-v1"}
        prompt_version = source_metadata.get("prompt_version", default_versions[record_type])
        # Deterministic request key enables idempotent retries and unique-index
        # coordination across concurrent workers.
        unlinked_result = payload.get("report") if record_type != "paper_analysis" and not source_ids else None
        identity = [result_type, source_hashes, source_ids, config, requested_model, prompt_version, unlinked_result]
        cache_key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with SessionLocal.begin() as session:
            if session.bind is not None and session.bind.dialect.name == "postgresql":
                session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": cache_key})
            existing = session.scalar(select(AnalysisReport).where(AnalysisReport.cache_key == cache_key))
            if existing:
                return str(existing.id)
            record = AnalysisReport(
                analysis_type=result_type,
                cache_key=cache_key,
                source_hashes=source_hashes,
                configuration=config,
                model=requested_model,
                prompt_version=prompt_version,
                status="completed",
                report=payload,
            )
            session.add(record)
            session.flush()
            return str(record.id)

    @_storage_guard
    def _get(self, identifier: str, record_type: str) -> dict[str, Any] | None:
        try:
            record_id = UUID(str(identifier))
        except (ValueError, TypeError, AttributeError):
            return None
        with SessionLocal() as session:
            row = session.get(AnalysisReport, record_id)
            if row is None or row.analysis_type != self._TYPES[record_type] or row.status != "completed":
                return None
            payload = _payload_with_canonical_id(row)
            model = {
                "paper_analysis": PaperAnalysisResult,
                "research_gap": ResearchGapResult,
                "comparison": ComparisonResult,
            }[record_type]
            payload = model.model_validate(payload).model_dump(mode="json")
            return payload

    def save_paper_analysis(self, analysis): return self._save("paper_analysis", analysis)
    def get_paper_analysis(self, analysis_id): return self._get(analysis_id, "paper_analysis")
    def save_gap_analysis(self, analysis): return self._save("research_gap", analysis)
    def get_gap_analysis(self, analysis_id): return self._get(analysis_id, "research_gap")
    def save_comparison(self, analysis): return self._save("comparison", analysis)
    def get_comparison(self, analysis_id): return self._get(analysis_id, "comparison")

    @_storage_guard
    def list_paper_analyses(self, *, offset=0, limit=50):
        with SessionLocal() as session:
            statement = select(AnalysisReport).where(
                AnalysisReport.analysis_type == "paper_analysis",
                AnalysisReport.status == "completed",
            )
            total = session.scalar(select(func.count()).select_from(AnalysisReport).where(
                AnalysisReport.analysis_type == "paper_analysis",
                AnalysisReport.status == "completed",
            )) or 0
            rows = session.scalars(statement.order_by(AnalysisReport.created_at.desc()).offset(offset).limit(limit)).all()
            items = []
            for row in rows:
                payload = row.report or {}
                items.append({
                    "analysis_id": str(row.id),
                    "record_type": "paper_analysis",
                    "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat(),
                    "source_metadata": payload.get("source_metadata", {}),
                    "source_analysis_ids": [],
                })
            return {"items": items, "offset": offset, "limit": limit, "total": total}

    def analysis_exists(self, analysis_id):
        return any(self._get(analysis_id, kind) is not None for kind in self._TYPES)

    @_storage_guard
    def find_paper_analysis(self, source_sha256, *, model=None, prompt_version=None):
        with SessionLocal() as session:
            rows = session.scalars(select(AnalysisReport).where(
                AnalysisReport.analysis_type == "paper_analysis",
                AnalysisReport.status == "completed",
            )).all()
            for row in rows:
                payload = row.report or {}
                source = payload.get("source_metadata") or {}
                provider = (payload.get("metadata") or {}).get("provider") or {}
                if (source.get("source_sha256") == source_sha256
                    and (prompt_version is None or source.get("prompt_version") == prompt_version)
                    and (model is None or source.get("requested_model") == model or provider.get("model") == model)):
                    return _payload_with_canonical_id(row)
        return None

    @_storage_guard
    def find_gap_analysis(self, source_analysis_ids, configuration, *, model=None, prompt_version="research-gap-v2"):
        source_ids = sorted(str(value) for value in source_analysis_ids)
        with SessionLocal() as session:
            rows = session.scalars(select(AnalysisReport).where(
                AnalysisReport.analysis_type == "research_gap",
                AnalysisReport.status == "completed",
            )).all()
            for row in rows:
                payload = row.report or {}
                metadata = payload.get("metadata") or {}
                provider = metadata.get("provider") or {}
                if (sorted(payload.get("source_analysis_ids", [])) == source_ids
                    and payload.get("configuration_applied", {}) == configuration
                    and (model is None or metadata.get("requested_model") == model or provider.get("model") == model or row.model == model)
                    and row.prompt_version == prompt_version):
                    return _payload_with_canonical_id(row)
        return None

    @_storage_guard
    def find_comparison(self, source_analysis_ids, *, model=None, prompt_version="cross-paper-comparison-v1"):
        source_ids = sorted(str(value) for value in source_analysis_ids)
        with SessionLocal() as session:
            rows = session.scalars(select(AnalysisReport).where(
                AnalysisReport.analysis_type == "cross_paper_analysis",
                AnalysisReport.status == "completed",
            )).all()
            for row in rows:
                payload = row.report or {}
                provider = ((payload.get("metadata") or {}).get("provider") or {})
                metadata = payload.get("metadata") or {}
                if (sorted(payload.get("source_analysis_ids", [])) == source_ids
                    and (model is None or metadata.get("requested_model") == model or provider.get("model") == model or row.model == model)
                    and row.prompt_version == prompt_version):
                    return _payload_with_canonical_id(row)
        return None
