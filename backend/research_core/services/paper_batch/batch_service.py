"""Bounded 20-paper batch processing integrating cache reuse, deduplication, and model escalation."""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

import file_storage
from pydantic import ValidationError

from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository
from adapters.persistence.postgres_research import PostgresResearchRepository
from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisParsingError, AnalysisRepositoryError
from research_core.prompts.paper_analysis import PAPER_ANALYSIS_PROMPT
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.model_router import RoleBasedModelRouter
from research_core.schemas.common import AnalysisMetadata, ProviderMetadata
from research_core.schemas.paper_analysis import PaperAnalysisData, PaperAnalysisResult
from research_core.services.paper_batch.context_budget import ContextBudgetManager, estimate_tokens
from research_core.services.paper_batch.section_extractor import (
    PaperChunk,
    chunk_paper_sections,
    extract_pages_from_pdf,
)
from research_core.utils.json_parser import parse_json_response

logger = logging.getLogger(__name__)


def _normalize_paper_text_prompt(chunks: list[PaperChunk], filename: str) -> str:
    body = "\n\n---\n\n".join(c.text for c in chunks)
    return (
        f"{PAPER_ANALYSIS_PROMPT}\n\n"
        f"DOCUMENT FILENAME: {filename}\n"
        "Preserve page numbers (e.g. 'Page 3') in supporting_evidence and quantitative claims when visible in text.\n"
        "Do not invent missing fields or unstated metrics.\n\n"
        f"EXTRACTED PAPER SECTIONS:\n{body}"
    )


class PaperBatchService:
    """Persistent bounded-concurrency multi-paper analyzer reusing existing AnalysisReport cache."""

    def __init__(
        self,
        *,
        orchestration_repo: PostgresOrchestrationRepository | None = None,
        research_repo: PostgresResearchRepository | None = None,
        model_router: RoleBasedModelRouter | None = None,
        pdf_adapter: PDFAdapter | None = None,
    ) -> None:
        self.repo = orchestration_repo or PostgresOrchestrationRepository()
        self.research_repo = research_repo or PostgresResearchRepository()
        self.router = model_router or RoleBasedModelRouter()
        settings = PlatformSettings.from_env()
        self.pdf_adapter = pdf_adapter or PDFAdapter(
            settings.storage.upload_temp_dir, settings.storage.max_pdf_bytes
        )
        self.budget = ContextBudgetManager()
        self._dedup_lock = threading.Lock()
        self._inflight_hashes: dict[tuple[str, str], threading.Event] = {}

    def submit_and_run_batch(
        self,
        *,
        owner_id: str,
        papers: list[dict[str, Any]],
        project_id: str | None = None,
        task_id: str | None = None,
        max_concurrency: int | None = None,
        background: bool = False,
        progress_callback: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Validate up to 20 papers, check cache first, and execute missing analyses safely."""
        if not papers:
            raise ValueError("Supply at least one paper for batch analysis.")
        if len(papers) > 20:
            raise ValueError("Batch size exceeds maximum of 20 papers.")

        cfg = PlatformSettings.from_env().agents
        conc = max(1, min(int(max_concurrency or cfg.max_parallel_papers), 6))

        normalized_items: list[dict[str, Any]] = []
        for entry in papers:
            path_str = str(entry.get("file_path") or "")
            fhash = str(entry.get("file_hash") or "").strip()
            if not fhash and path_str:
                try:
                    with file_storage.LocalFiles() as files:
                        fhash = file_storage.file_sha256(files.path(path_str, file_storage.WORKSPACE))
                except OSError:
                    pass  # reported as missing_file when the paper is analyzed
            normalized_items.append(
                {
                    "project_paper_id": entry.get("project_paper_id"),
                    "filename": entry.get("filename") or (file_storage.file_name(path_str) if path_str else "paper.pdf"),
                    "file_path": path_str,
                    "file_hash": fhash,
                    "status": "uploaded",
                    "prompt_version": "paper-analysis-v1",
                }
            )

        batch = self.repo.create_batch(
            owner_id=owner_id,
            items=normalized_items,
            project_id=project_id,
            task_id=task_id,
            max_concurrency=conc,
            configuration={"max_concurrency": conc, "prompt_version": "paper-analysis-v1"},
        )

        if background:
            t = threading.Thread(
                target=self.execute_batch,
                kwargs={"owner_id": owner_id, "batch_id": batch["id"], "progress_callback": progress_callback},
                daemon=True,
                name=f"paper-batch-{batch['id'][:8]}",
            )
            t.start()
            return batch

        return self.execute_batch(owner_id=owner_id, batch_id=batch["id"], progress_callback=progress_callback)

    def execute_batch(
        self,
        *,
        owner_id: str,
        batch_id: str,
        progress_callback: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        batch = self.repo.get_batch(owner_id, batch_id, include_paths=True)
        if batch is None:
            raise AnalysisRepositoryError("Batch was not found for this user.")

        self.repo.refresh_batch_counters(owner_id, batch_id, status_override="analyzing")
        items = batch["items"]
        missing_by_hash: dict[str, list[dict[str, Any]]] = {}

        # 1. Cache lookup phase across all batch items before triggering any LLM calls.
        for it in items:
            self.repo.update_batch_item(owner_id, batch_id, it["id"], status="cache_check")
            cached = (
                self.research_repo.find_paper_analysis(
                    it["file_hash"], model=None, prompt_version="paper-analysis-v1"
                )
                if it.get("file_hash")
                else None
            )
            if cached is not None:
                analysis_id = (cached.get("metadata") or {}).get("analysis_id")
                model_used = ((cached.get("metadata") or {}).get("provider") or {}).get("model")
                provider_used = ((cached.get("metadata") or {}).get("provider") or {}).get("provider")
                self.repo.update_batch_item(
                    owner_id,
                    batch_id,
                    it["id"],
                    status="cached",
                    cached_hit=True,
                    analysis_report_id=analysis_id,
                    provider=provider_used,
                    model=model_used,
                )
                if progress_callback:
                    progress_callback(
                        "paper_cache_hit",
                        {"batch_id": batch_id, "item_id": it["id"], "analysis_id": analysis_id, "filename": it["filename"]},
                    )
            else:
                self.repo.update_batch_item(owner_id, batch_id, it["id"], status="queued")
                missing_by_hash.setdefault(it["file_hash"] or it["id"], []).append(it)
                if progress_callback:
                    progress_callback(
                        "paper_analysis_queued",
                        {"batch_id": batch_id, "item_id": it["id"], "filename": it["filename"]},
                    )

        # 2. Bounded concurrent analysis phase for unique missing paper hashes.
        max_conc = max(1, int(batch.get("max_concurrency") or 2))
        if missing_by_hash:
            with ThreadPoolExecutor(max_workers=min(max_conc, len(missing_by_hash))) as pool:
                futs = {
                    pool.submit(
                        self._analyze_group_for_hash,
                        owner_id=owner_id,
                        batch_id=batch_id,
                        group_items=group,
                        progress_callback=progress_callback,
                    ): fhash
                    for fhash, group in missing_by_hash.items()
                }
                for fut in as_completed(futs):
                    try:
                        fut.result()
                    except Exception as exc:
                        logger.warning("Batch item group failed cleanly: %s", exc)

        # 3. Compute final batch status accurately without silencing failures.
        current = self.repo.refresh_batch_counters(owner_id, batch_id)
        if not current:
            return batch
        if current.get("cancel_requested"):
            final_status = "cancelled"
        elif current["failed_count"] > 0 and current["completed_count"] > 0:
            final_status = "partial"
        elif current["failed_count"] > 0 and current["completed_count"] == 0:
            final_status = "failed"
        else:
            final_status = "completed"

        summary = None
        if current["failed_count"] > 0:
            summary = f"{current['failed_count']} of {current['total_papers']} papers failed analysis."
        return self.repo.refresh_batch_counters(
            owner_id,
            batch_id,
            status_override=final_status,
            error_summary=summary,
        )

    def _analyze_group_for_hash(
        self,
        *,
        owner_id: str,
        batch_id: str,
        group_items: list[dict[str, Any]],
        progress_callback: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        batch_now = self.repo.get_batch(owner_id, batch_id)
        if batch_now and batch_now.get("cancel_requested"):
            for it in group_items:
                self.repo.update_batch_item(owner_id, batch_id, it["id"], status="cancelled")
            return

        # Papers kept in R2 are downloaded while their text is extracted.
        with file_storage.LocalFiles() as files:
            self._analyze_group_file(owner_id, batch_id, group_items, files, progress_callback)

    def _analyze_group_file(
        self,
        owner_id: str,
        batch_id: str,
        group_items: list[dict[str, Any]],
        files: file_storage.LocalFiles,
        progress_callback: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        primary = group_items[0]
        stored_path = primary.get("file_path") or ""
        file_path = None
        missing_reason = "Source PDF path missing for batch analysis."
        if stored_path:
            try:
                file_path = files.path(stored_path, file_storage.WORKSPACE)
            except OSError as exc:
                missing_reason = f"Source PDF could not be opened: {exc}"[:500]
        if file_path is None or not file_path.exists():
            for it in group_items:
                self.repo.update_batch_item(
                    owner_id,
                    batch_id,
                    it["id"],
                    status="failed",
                    error_category="missing_file",
                    error_message=missing_reason,
                )
            return

        for it in group_items:
            self.repo.update_batch_item(owner_id, batch_id, it["id"], status="extracting")
        if progress_callback:
            progress_callback(
                "paper_analysis_started",
                {"batch_id": batch_id, "item_id": primary["id"], "filename": primary["filename"]},
            )

        try:
            validated = self.pdf_adapter.validate(file_path)
            pages = extract_pages_from_pdf(validated.path)
            chunks = chunk_paper_sections(pages)
            prompt_text = _normalize_paper_text_prompt(chunks, primary["filename"])
        except Exception as exc:
            for it in group_items:
                self.repo.update_batch_item(
                    owner_id,
                    batch_id,
                    it["id"],
                    status="failed",
                    error_category="extraction_error",
                    error_message=str(exc)[:500],
                )
            return

        for it in group_items:
            self.repo.update_batch_item(owner_id, batch_id, it["id"], status="analyzing")

        est_tokens = estimate_tokens(prompt_text)
        cfg = PlatformSettings.from_env().agents
        escalated = False
        analysis_model: PaperAnalysisData | None = None
        last_exc: Exception | None = None
        used_provider = ""
        used_model = ""
        used_usage: dict[str, Any] = {}

        attempts = 2 if cfg.enable_model_escalation else 1
        for attempt_idx in range(attempts):
            try:
                selection = self.router.select(
                    role="paper_analyst",
                    task_complexity="high" if escalated else "standard",
                    requires_structured_output=True,
                    requires_tool_calling=False,
                    requires_streaming=False,
                    estimated_input_tokens=est_tokens,
                    output_reserve_tokens=cfg.paper_analysis_output_reserve_tokens,
                    escalated=escalated,
                )
                safe_prompt = self.budget.ensure_fits_or_trim(
                    prompt_text,
                    provider=selection.provider_name,
                    model=selection.model,
                    output_reserve_tokens=cfg.paper_analysis_output_reserve_tokens,
                )
                resp, chosen_sel = self.router.generate_with_fallback(
                    safe_prompt,
                    role="paper_analyst",
                    task_complexity="high" if escalated else "standard",
                    requires_structured_output=True,
                    estimated_input_tokens=estimate_tokens(safe_prompt),
                    output_reserve_tokens=cfg.paper_analysis_output_reserve_tokens,
                    response_mime_type="application/json",
                )
                used_provider = chosen_sel.provider_name
                used_model = resp.model
                used_usage = dict(resp.usage or {})
                for it in group_items:
                    self.repo.update_batch_item(
                        owner_id,
                        batch_id,
                        it["id"],
                        status="validating",
                        provider=used_provider,
                        model=used_model,
                    )
                raw = parse_json_response(resp.text)
                analysis_model = PaperAnalysisData.model_validate(raw)
                self.repo.log_provider_usage(
                    owner_id=owner_id,
                    task_id=batch_now.get("task_id") if batch_now else None,
                    role="paper_analyst",
                    provider=used_provider,
                    model=used_model,
                    prompt_tokens=int(used_usage.get("prompt_tokens") or 0),
                    completion_tokens=int(used_usage.get("completion_tokens") or 0),
                    total_tokens=int(used_usage.get("total_tokens") or 0),
                )
                break
            except ClassifiedProviderError as exc:
                last_exc = exc
                if not self.router.should_escalate(failure_category=exc.category):
                    break
                escalated = True
            except (AnalysisParsingError, ValidationError, ValueError) as exc:
                last_exc = exc
                if not self.router.should_escalate(reason="schema_validation_failure"):
                    break
                escalated = True
            except Exception as exc:
                last_exc = exc
                break

        if analysis_model is None:
            cat = getattr(last_exc, "category", type(last_exc).__name__ if last_exc else "analysis_failed")
            item_status = "rate_limited" if cat in {"rate_limited", "quota_exhausted"} else "failed"
            for it in group_items:
                self.repo.update_batch_item(
                    owner_id,
                    batch_id,
                    it["id"],
                    status=item_status,
                    retry_count=attempt_idx + 1,
                    error_category=str(cat),
                    error_message=str(last_exc)[:600] if last_exc else "Paper analysis failed.",
                )
            return

        # Persist canonical AnalysisReport via existing repository (reused across identical hashes in batch)
        result = PaperAnalysisResult(
            metadata=AnalysisMetadata(
                requested_model=used_model,
                provider=ProviderMetadata(provider=used_provider, model=used_model, usage=used_usage),
            ),
            document_name=primary["filename"],
            source_metadata={
                "source_sha256": validated.sha256,
                "size_bytes": validated.size_bytes,
                "requested_model": used_model,
                "prompt_version": "paper-analysis-v1",
                "section_chunks_count": len(chunks),
            },
            analysis=analysis_model,
        )
        canonical_id = self.research_repo.save_paper_analysis(result.model_dump(mode="json"))

        for it in group_items:
            self.repo.update_batch_item(
                owner_id,
                batch_id,
                it["id"],
                status="completed",
                cached_hit=False,
                analysis_report_id=str(canonical_id),
                provider=used_provider,
                model=used_model,
            )
            if progress_callback:
                progress_callback(
                    "paper_analysis_completed",
                    {
                        "batch_id": batch_id,
                        "item_id": it["id"],
                        "analysis_id": str(canonical_id),
                        "filename": it["filename"],
                        "provider": used_provider,
                        "model": used_model,
                    },
                )
