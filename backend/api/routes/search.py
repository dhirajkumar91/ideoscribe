import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse

import file_storage
from api.client_identity import optional_client_id
from database.document_repository import get_document_for_processing
from auth.ai_limit import check_daily_ai_limit, daily_ai_limit_reached
from auth.guest_quota import guest_search_quota
from api.routes.figures import serialize_figure
from api.schemas.search import (
    AnswerRequest,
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
    attach_answer,
    create_search_session,
    get_entry,
    recent_turns,
    set_generated_title,
)
from conversation.answer_writer import (
    MAX_SOURCES,
    MAX_SOURCES_SHOWN_PAPERS,
    Answer,
    build_answer_prompt,
    build_sources,
    stream_answer,
)
from conversation.turn_planner import (
    MAX_HISTORY_TURNS,
    HistoryTurn,
    TurnPlan,
    clean_filters,
    plan_turn,
)
from retrieval.focused import passages_within_documents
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


def _conversation_history(client_id, session_id):
    """Earlier questions of this chat, for reading a follow-up in context."""
    if not (client_id and session_id):
        return []
    try:
        rows = recent_turns(client_id, session_id, limit=MAX_HISTORY_TURNS)
    except Exception as exc:  # noqa: BLE001 - without history the message is read on its own
        print(f"[CHAT] Could not load conversation history: {type(exc).__name__}: {exc}")
        return []
    return [
        HistoryTurn(
            message=row["message"],
            searched_for=row["searched_for"],
            titles=row["titles"],
            filters=clean_filters(row["filters"]),
            id=row.get("id"),
            numbers=row.get("numbers") or [],
        )
        for row in rows
    ]


def _plan_search(request, client_id):
    """What to search for: the message read together with the chat so far."""
    message = request.query.strip()
    if request.literal:
        return TurnPlan("search", message, message, "literal"), []
    # The model is used for signed-in chats while today's AI allowance lasts;
    # otherwise rules only (still handles greetings and year/source filters).
    try:
        allow_model = bool(client_id) and not daily_ai_limit_reached()
    except Exception:  # noqa: BLE001
        allow_model = False
    history = _conversation_history(client_id, request.session_id)
    return plan_turn(message, history, allow_model=allow_model), history


def _card_number(paper, index):
    number = paper.get("card_number")
    return number if isinstance(number, int) else index + 1


def _papers_payload(plan, history, client_id):
    """Answer a question about papers already shown: those papers again, with
    passages matched to the new question. None when they cannot be found."""
    previous = history[-1] if history else None
    entry = get_entry(client_id, previous.id) if previous and previous.id else None
    shown = (entry or {}).get("snapshot", {}).get("results") or []
    if not shown:
        return None
    numbered = [(_card_number(paper, i), paper) for i, paper in enumerate(shown)]
    chosen = [(n, paper) for n, paper in numbered if not plan.papers or n in plan.papers]
    if not chosen:
        return None

    try:
        fresh = passages_within_documents(plan.query, [paper["document_id"] for _, paper in chosen])
    except Exception as exc:  # noqa: BLE001 - keep the passages they were shown with
        print(f"[CHAT] Focused passages failed: {type(exc).__name__}: {exc}")
        fresh = {}

    results = []
    for number, paper in chosen:
        doc_id = str(paper.get("document_id"))
        passages = fresh.get(doc_id)
        results.append({
            **paper,
            "card_number": number,
            "relevant_passages": [serialize_passage(p) for p in passages] if passages else paper.get("relevant_passages") or [],
        })
    kept = {str(paper.get("document_id")) for paper in results}
    tables = [t for t in entry["snapshot"].get("relevant_tables") or [] if str(t.get("document_id")) in kept]
    return {
        "query": plan.query,
        "total_results": len(results),
        "results": results,
        "total_tables": len(tables),
        "relevant_tables": tables,
        "total_figures": sum(len(paper.get("relevant_figures") or []) for paper in results),
        "interpretation": {**plan.to_dict(), "based_on_entry_id": previous.id},
    }


def _published_year(value):
    text = str(value or "")
    return int(text[:4]) if len(text) >= 4 and text[:4].isdigit() else None


def _apply_filters(payload, filters, limit):
    """Keep only papers in the requested years and sources (and their tables)."""
    if not filters:
        return payload
    year_from = filters.get("year_from")
    year_to = filters.get("year_to")
    sources = set(filters.get("sources") or [])

    def keep(paper):
        if sources and paper.get("source_name") not in sources:
            return False
        if year_from is None and year_to is None:
            return True
        year = _published_year(paper.get("published_date"))
        if year is None:
            return False
        return (year_from is None or year >= year_from) and (year_to is None or year <= year_to)

    results = [paper for paper in payload.get("results", []) if keep(paper)][:limit]
    kept_ids = {str(paper.get("document_id")) for paper in results}
    tables = [
        table for table in payload.get("relevant_tables", [])
        if str(table.get("document_id")) in kept_ids
    ]
    return {
        **payload,
        "results": results,
        "total_results": len(results),
        "relevant_tables": tables,
        "total_tables": len(tables),
        "total_figures": sum(len(paper.get("relevant_figures") or []) for paper in results),
    }


def _chat_reply_payload(plan):
    return {
        "query": plan.original,
        "total_results": 0,
        "results": [],
        "total_tables": 0,
        "relevant_tables": [],
        "total_figures": 0,
        "interpretation": plan.to_dict(),
        "reply": plan.reply,
    }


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

    plan, history = _plan_search(request, client_id)
    if plan.kind == "chat":
        # A reply without searching; it is not saved and does not count as a question.
        return _chat_reply_payload(plan)

    payload = _papers_payload(plan, history, client_id) if plan.kind == "papers" and client_id else None
    if payload is None:
        if plan.kind == "papers":
            # The earlier papers are gone: search the question instead.
            plan = TurnPlan("search", plan.query, plan.original, "fallback", follow_up=True)
        # Filters are applied after retrieval, so ask for more papers to filter from.
        wanted = min(50, request.limit * 3) if plan.filters else request.limit
        payload = _run_search(request.model_copy(update={"query": plan.query, "limit": wanted}))
        payload = {**_apply_filters(payload, plan.filters, request.limit), "interpretation": plan.to_dict()}

    if not client_id:
        return payload

    # Save to the caller's Recents with the user's own words; the snapshot
    # keeps what was searched. The cached payload is shared between
    # requests, so IDs go on a copy.
    query = request.query.strip()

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
            title=fallback_title(plan.query),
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
        plan.query,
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


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/answer/")
def answer_endpoint(
    request: AnswerRequest,
    client_id: str | None = Depends(optional_client_id),
):
    """Write a short answer to a saved question from the papers it found (streamed).

    Server-sent events: "token" {"text"} as the answer is written, then
    "done" {"answer"} with the final text, cited papers and follow-up
    questions (also saved into the chat), or "error" {"message"}.
    """
    if not isinstance(client_id, str) or not client_id:
        raise HTTPException(status_code=401, detail="Sign in to get written answers.")
    entry = get_entry(client_id, request.entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="This question was not found in your chats.")
    check_daily_ai_limit()

    snapshot = entry["snapshot"]
    interpretation = snapshot.get("interpretation") or {}
    about_shown = interpretation.get("kind") == "papers"
    sources = build_sources(
        snapshot.get("results") or [],
        max_sources=MAX_SOURCES_SHOWN_PAPERS if about_shown else MAX_SOURCES,
    )
    if not sources:
        raise HTTPException(status_code=400, detail="There are no papers to answer from.")

    try:
        earlier = recent_turns(client_id, entry["session_id"], limit=MAX_HISTORY_TURNS + 1)
    except Exception as exc:  # noqa: BLE001 - answer without the conversation instead
        print(f"[CHAT ANSWER] Could not load history: {type(exc).__name__}: {exc}")
        earlier = []
    ids = [turn["id"] for turn in earlier]
    history = earlier[: ids.index(entry["id"])] if entry["id"] in ids else earlier

    prompt = build_answer_prompt(
        message=entry["query"],
        searched_for=interpretation.get("query") or snapshot.get("query") or entry["query"],
        filters=interpretation.get("filters") or None,
        sources=sources,
        history=history,
        about_shown_papers=about_shown,
    )

    request_context = copy_context()  # who is asking, for AI usage counting

    def events():
        try:
            for item in stream_answer(prompt, sources, context=request_context, step="chat_answer"):
                if isinstance(item, Answer):
                    saved = item.to_dict()
                    try:
                        attach_answer(client_id, entry["id"], saved)
                    except Exception as exc:  # noqa: BLE001 - the answer is still shown
                        print(f"[CHAT ANSWER] Could not save answer: {type(exc).__name__}: {exc}")
                    yield _sse("done", {"answer": saved})
                else:
                    yield _sse("token", {"text": item})
        except Exception as exc:  # noqa: BLE001 - the papers are still shown
            print(f"[CHAT ANSWER] Failed: {type(exc).__name__}: {exc}")
            yield _sse("error", {"message": "A written answer could not be produced right now. The papers below are unaffected."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # No proxy buffering, so words appear as they are written.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ handoff to the paper tools

MAX_HANDOFF_PDF_BYTES = 50 * 1024 * 1024  # the paper tools and projects take PDFs up to 50 MB


def _read_library_pdf(file_path):
    """The stored PDF's bytes: a file on this machine, or one kept in R2."""
    path = Path(str(file_path))
    if path.is_file():
        if path.stat().st_size > MAX_HANDOFF_PDF_BYTES:
            raise ValueError("too large")
        return path.read_bytes()
    if file_storage.is_stored_name(str(file_path)):
        if file_storage.size(str(file_path)) > MAX_HANDOFF_PDF_BYTES:
            raise ValueError("too large")
        return file_storage.read_bytes(str(file_path))
    raise FileNotFoundError(str(file_path))


def _download_name(document):
    name = str(document.get("original_filename") or "").strip()
    if not name.lower().endswith(".pdf"):
        title = re.sub(r"[^\w\- ]+", "", str(document.get("title") or "paper")).strip()[:80] or "paper"
        name = f"{title}.pdf"
    return name


@router.get("/documents/{document_id}/pdf")
def library_pdf(document_id: str, client_id: str | None = Depends(optional_client_id)):
    """A library paper's PDF, so a chat card can hand it to "Find gaps" or a project."""
    if not isinstance(client_id, str) or not client_id:
        raise HTTPException(status_code=401, detail="Sign in to use library papers in the paper tools.")
    document = get_document_for_processing(document_id)
    if not document or document.get("processing_status") != "completed" or not document.get("file_path"):
        raise HTTPException(status_code=404, detail="This paper's PDF is not in the library.")
    try:
        data = _read_library_pdf(document["file_path"])
    except ValueError:
        raise HTTPException(status_code=413, detail="This PDF is larger than the 50 MB the paper tools accept.")
    except (FileNotFoundError, OSError) as exc:
        print(f"[HANDOFF] PDF missing for {document_id}: {type(exc).__name__}: {exc}")
        raise HTTPException(status_code=404, detail="This paper's PDF is not in the library.")
    name = _download_name(document)
    ascii_name = name.encode("ascii", "ignore").decode() or "paper.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_name.replace(chr(34), "")}"; filename*=UTF-8\'\'{quote(name)}',
            "Cache-Control": "private, max-age=3600",
        },
    )

