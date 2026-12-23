import copy
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, datetime
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from api.client_identity import optional_client_id
from auth.ai_limit import check_daily_ai_limit, daily_ai_limit_reached
from auth.guest_quota import guest_search_quota
from api.routes.figures import serialize_figure
from api.schemas.search import (
    DocumentSummaryRequest,
    SearchRequest,
    SearchResponse,
    SearchSummary,
)
from database.search_repository import (
    get_document_metadata,
    get_document_tables,
)
from database.research_session_repository import (
    MAX_ENTRIES_PER_SESSION,
    SessionFullError,
    append_search_entry,
    attach_document_summary,
    count_entries,
    create_search_session,
    set_generated_title,
)
from retrieval.pipeline import search_research_papers
from retrieval.table_display import build_table_display
from summarization.session_titles import fallback_title, generate_session_title
from retrieval.cache import (
    cache_document_summary,
    cache_search_result,
    get_cached_document_summary,
    get_cached_search_result,
)
from summarization.summarizer import (
    build_summary,
    load_full_document_evidence,
)

router = APIRouter()


def serialize_value(value):
    """Convert UUIDs and dates into JSON-friendly values."""

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, dict):
        return {
            key: serialize_value(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [serialize_value(item) for item in value]

    return value


def serialize_passage(passage):
    """Serialize one passage without repeating text already present in blocks."""

    serialized = dict(passage)
    blocks = serialized.get("blocks")

    # Structured blocks are the canonical display representation. Preserve
    # content only for legacy passages that do not have usable blocks.
    has_structured_blocks = isinstance(blocks, list) and any(
        isinstance(block, dict)
        and isinstance(block.get("text"), str)
        and block["text"].strip()
        for block in blocks
    )

    if has_structured_blocks:
        serialized.pop("content", None)

    return serialize_value(serialized)


def serialize_paper(paper):
    """Serialize a paper without duplicating tables or exposing local paths."""

    serialized = {}

    for key, value in paper.items():
        # Tables are returned once in SearchResponse.relevant_tables.
        if key == "relevant_tables":
            serialized[key] = []
            continue

        # Never expose server-local filesystem paths through the public API.
        if key == "file_path":
            continue

        if key == "relevant_figures":
            serialized[key] = [
                serialize_value(serialize_figure(figure))
                for figure in (value or [])
            ]
        elif key == "authors":
            serialized[key] = serialize_value(value or [])
        elif key == "relevant_passages":
            serialized[key] = [serialize_passage(item) for item in (value or [])]
        else:
            serialized[key] = serialize_value(value)

    return serialized


def serialize_table(table):
    """
    Serialize the lightweight table preview.

    Heavy extraction fields are fetched later from GET /api/tables/{table_id}.
    Keep normalized table_data because the current UI uses it to render the
    initial table preview.
    """

    detail_fields = {
        "raw_table_data",
        "table_text",
        "footnotes",
        "page_fragments",
        "coordinates",
    }

    preview = {
        key: value
        for key, value in table.items()
        if key not in detail_fields and key != "file_path"
    }

    # Display grid: header row recognised (it is usually stored as the first
    # row of table_data), rows padded to one width, empty rows/columns and
    # dot leaders removed. Stored extraction data is not modified.
    display = build_table_display(table)
    preview["column_headers"] = display["columns"] or None
    preview["table_data"] = display["rows"]
    preview["header_source"] = display["header_source"]
    preview["numeric_columns"] = display["numeric_columns"]

    return serialize_value(preview)


def _fallback_summary(message):
    return {
        "status": "extractive",
        "model_used": None,
        "executive_synthesis": message,
        "key_findings_methods_quantitative_highlights": "Not supported by the retrieved evidence.",
        "research_gaps_limitations": "Not supported by the retrieved evidence.",
        "actionable_research_directions": "Not supported by the retrieved evidence.",
        "citations": [],
    }


def _preload_document_evidence(document_results, query):
    """Load full evidence once for all matched documents (or None on failure).

    ``build_summary`` falls back to loading evidence itself when this
    returns None, preserving previous behaviour exactly.
    """
    doc_ids = [
        str(paper.get("document_id"))
        for paper in document_results
        if paper.get("document_id") is not None
    ]
    if not doc_ids:
        return None

    try:
        return load_full_document_evidence(doc_ids, query)
    except Exception:
        return None


def _build_summaries(query, document_results, table_results, total_results):
    """Overall + per-document summaries, generated concurrently.

    Each summary is built from exactly the same inputs (query, results,
    tables, and per-document evidence) as the previous sequential loop;
    only the independent generations overlap in time and are collected
    back in the original order. Evidence is loaded once and each call
    receives its own deep copy, so isolation is identical to before.
    """
    evidence = _preload_document_evidence(document_results, query)

    overall_evidence = copy.deepcopy(evidence) if evidence is not None else None

    per_doc_jobs = []
    for paper in document_results:
        doc_id = str(paper.get("document_id", ""))
        doc_tables = [
            table for table in table_results
            if str(table.get("document_id")) == doc_id
        ]
        doc_evidence = None
        if evidence is not None:
            doc_evidence = {doc_id: copy.deepcopy(evidence.get(doc_id, {}))}
        per_doc_jobs.append((doc_id, paper, doc_tables, doc_evidence))

    def build_overall():
        try:
            return build_summary(
                query=query,
                results=document_results,
                tables=table_results,
                total_results=total_results,
                document_evidence=overall_evidence,
            )
        except Exception:
            return _fallback_summary(
                "Summarization fell back to extractive mode for this request due to an error."
            )

    def build_per_document(doc_id, paper, doc_tables, doc_evidence):
        try:
            return build_summary(
                query=query,
                results=[paper],
                tables=doc_tables,
                total_results=1 if paper else 0,
                document_evidence=doc_evidence,
            )
        except Exception:
            return _fallback_summary(
                "Summarization fell back to extractive mode due to an error."
            )

    workers = max(1, min(4, 1 + len(per_doc_jobs)))
    # copy_context: worker threads keep the request's token-usage action.
    with ThreadPoolExecutor(max_workers=workers) as executor:
        overall_future = executor.submit(copy_context().run, build_overall)
        per_doc_futures = [
            executor.submit(
                copy_context().run,
                build_per_document,
                doc_id,
                paper,
                doc_tables,
                doc_evidence,
            )
            for doc_id, paper, doc_tables, doc_evidence in per_doc_jobs
        ]
        summary = overall_future.result()
        per_document_summaries = {
            doc_id: future.result()
            for (doc_id, _, _, _), future in zip(per_doc_jobs, per_doc_futures)
        }

    return summary, per_document_summaries


def _build_document_summary(query, document_id):
    """Build (or fetch from cache) the summary for one document on demand."""
    cached = get_cached_document_summary(query, document_id)
    if cached is not None:
        return cached

    check_daily_ai_limit()

    metadata = get_document_metadata(document_id)
    if metadata is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    tables_by_doc = get_document_tables([str(document_id)]) or {}
    doc_tables = tables_by_doc.get(str(document_id), [])

    document = serialize_value(dict(metadata))
    document["relevant_passages"] = []

    evidence = _preload_document_evidence([document], query)

    summary = build_summary(
        query=query,
        results=[document],
        tables=doc_tables,
        total_results=1,
        document_evidence=evidence,
    )

    serialized_summary = serialize_value(summary)
    cache_document_summary(query, document_id, serialized_summary)
    return serialized_summary


@router.post("/summary/", response_model=SearchSummary, response_model_exclude_none=True)
def document_summary_endpoint(
    request: DocumentSummaryRequest,
    client_id: str | None = Depends(optional_client_id),
):
    """Return the per-document summary for progressive search rendering."""
    try:
        summary = _build_document_summary(
            query=request.query.strip(),
            document_id=request.document_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="An error occurred while summarizing the document.",
        ) from exc

    if client_id and request.entry_id:
        try:
            attach_document_summary(client_id, request.entry_id, request.document_id, summary)
        except Exception as exc:  # noqa: BLE001 - saving must not fail the summary
            print(f"[RECENTS] Could not save summary: {type(exc).__name__}: {exc}")

    return summary


def _store_generated_title(session_id, query, paper_titles):
    """Background task: replace the fallback title with a model-written one."""
    try:
        if daily_ai_limit_reached():
            return  # the chat keeps its fallback title
        title = generate_session_title(query, paper_titles)
        if title:
            set_generated_title(session_id, title)
    except Exception as exc:  # noqa: BLE001 - background best-effort
        print(f"[RECENTS] Title generation failed: {type(exc).__name__}: {exc}")


SESSION_FULL_DETAIL = (
    f"This chat has reached its limit of {MAX_ENTRIES_PER_SESSION} questions. "
    "Start a new chat to keep researching."
)


@router.post(
    "/",
    response_model=SearchResponse,
    response_model_exclude_none=True,
    dependencies=[Depends(guest_search_quota)],
)
def search_endpoint(
    request: SearchRequest,
    background_tasks: BackgroundTasks = None,
    client_id: str | None = Depends(optional_client_id),
):
    # FastAPI injects the actual client ID. Direct unit-test calls do not,
    # so treat the Depends marker as an unauthenticated call.
    if not isinstance(client_id, str):
        client_id = None

    if background_tasks is None:
        background_tasks = BackgroundTasks()

    continue_session = bool(client_id and request.session_id)

    # Refuse a full chat before running the (expensive) search.
    if continue_session:
        try:
            existing = count_entries(client_id, request.session_id)
        except Exception as exc:
            print(
                f"[RECENTS] Could not count session entries: "
                f"{type(exc).__name__}: {exc}"
            )
            existing = None

        if existing is not None and existing >= MAX_ENTRIES_PER_SESSION:
            raise HTTPException(status_code=409, detail=SESSION_FULL_DETAIL)

    payload = _run_search(request)

    if not client_id:
        return payload

    # Save to the caller's Recents. The cached payload is shared between
    # requests, so IDs go on a copy.
    query = payload.get("query") or request.query.strip()

    try:
        if continue_session:
            appended = append_search_entry(
                client_id,
                request.session_id,
                query,
                payload,
            )

            if appended is not None:
                entry_id, entry_count = appended
                return {
                    **payload,
                    "session_id": request.session_id,
                    "entry_id": entry_id,
                    "entry_count": entry_count,
                }

            # Session was deleted meanwhile: create a new one.

        session_id, entry_id = create_search_session(
            owner_id=client_id,
            query=query,
            snapshot=payload,
            title=fallback_title(query),
        )

    except SessionFullError as exc:
        raise HTTPException(
            status_code=409,
            detail=SESSION_FULL_DETAIL,
        ) from exc

    except Exception as exc:
        print(
            f"[RECENTS] Could not save search: "
            f"{type(exc).__name__}: {exc}"
        )
        return payload

    paper_titles = [
        paper.get("title")
        for paper in payload.get("results", [])
    ]

    background_tasks.add_task(
        _store_generated_title,
        session_id,
        query,
        paper_titles,
    )

    return {
        **payload,
        "session_id": session_id,
        "entry_id": entry_id,
        "entry_count": 1,
    }

def _run_search(request: SearchRequest):
    try:
        cached_payload = get_cached_search_result(
            request.query,
            limit=request.limit,
            include_summaries=request.include_summaries,
        )
        if cached_payload is not None:
            return cached_payload

        # Searching itself is always allowed; only summaries use the allowance.
        if request.include_summaries:
            check_daily_ai_limit()

        search_data = search_research_papers(
            query=request.query,
            limit=request.limit,
            chunk_pool_size=max(request.limit * 5, 50),
            passages_per_document=2,
            table_pool_size=max(request.limit * 2, 10),
            tables_per_document=2,
        )

        document_results = search_data.get("results", [])
        table_results = search_data.get("relevant_tables", [])

        serialized_results = [
            serialize_paper(paper)
            for paper in document_results
        ]
        serialized_tables = [
            serialize_table(table)
            for table in table_results
        ]

        if request.include_summaries:
            # Overall + per-document summaries from identical inputs as
            # before; independent generations now overlap instead of
            # running strictly one after another.
            summary, per_document_summaries = _build_summaries(
                query=request.query.strip(),
                document_results=document_results,
                table_results=table_results,
                total_results=len(serialized_results),
            )

            for serialized, paper in zip(serialized_results, document_results):
                doc_id = str(paper.get("document_id", ""))
                serialized["summary"] = per_document_summaries.get(doc_id)
        else:
            # Deferred summaries: retrieval results return promptly and
            # per-document summaries are fetched on demand afterwards.
            summary = {
                "status": "unavailable",
                "model_used": None,
                "executive_synthesis": "",
                "key_findings_methods_quantitative_highlights": "",
                "research_gaps_limitations": "",
                "actionable_research_directions": "",
                "citations": [],
            }

            for serialized in serialized_results:
                serialized["summary"] = None

        payload = {
            "query": request.query.strip(),
            "total_results": len(serialized_results),
            "results": serialized_results,
            "total_tables": len(serialized_tables),
            "relevant_tables": serialized_tables,
            "total_figures": sum(
                len(paper.get("relevant_figures") or [])
                for paper in serialized_results
            ),
            "summary": summary,
        }

        cache_search_result(
            request.query,
            payload,
            limit=request.limit,
            include_summaries=request.include_summaries,
        )

        return payload

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        # Keep internal exception details in server logs, not in the API response.
        raise HTTPException(
            status_code=500,
            detail="An error occurred while searching research papers.",
        ) from exc
