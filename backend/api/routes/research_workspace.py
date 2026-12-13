"""Owner-scoped endpoints for research workspace synchronization and chat."""

from __future__ import annotations

import json
import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from adapters.persistence.postgres_chat import PostgresResearchChatRepository
from adapters.storage.research_documents import research_storage_root, store_research_pdf
from api.client_identity import required_client_id
from api.schemas.research_workspace import (
    ChatRequest, ConversationCreateRequest, ConversationUpdateRequest,
    ProjectSyncRequest, ProjectResearchRequest, ResearchNoteRequest,
)
from database.session import DATABASE_URL
from research_core.exceptions import DocumentValidationError, ResearchCoreError
from research_core.providers.llm.gemini import GeminiProvider

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_PDF_BYTES = 50 * 1024 * 1024
_CHECKPOINTER_SETUP_LOCK = threading.Lock()
_CHECKPOINTER_READY = False
_MAX_EXTERNAL_PAPER_ID_LENGTH = 500
_RUNNING_EXECUTIONS: dict[str, threading.Event] = {}
_RUNNING_EXECUTIONS_LOCK = threading.Lock()


def _repository() -> PostgresResearchChatRepository:
    return PostgresResearchChatRepository()


def _project_or_404(repository, owner_id: str, external_id: str):
    if os.getenv("RESEARCH_REPOSITORY_BACKEND", "postgres").strip().lower() != "postgres":
        raise HTTPException(status_code=503, detail="Project workspace features require the PostgreSQL research repository.")
    project = repository.get_project(owner_id, external_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project was not found for this client.")
    return project


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _checkpointer_context():
    """Create a durable PostgresSaver tied to an authorized conversation thread."""
    try:
        from langgraph.checkpoint.postgres import PostgresSaver
    except ImportError as exc:
        raise RuntimeError("LangGraph PostgreSQL checkpointer is unavailable") from exc
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    connection_string = DATABASE_URL.set(drivername="postgresql").render_as_string(hide_password=False)
    return PostgresSaver.from_conn_string(connection_string)


@router.post("/projects/sync")
def sync_project(body: ProjectSyncRequest, owner_id: str = Depends(required_client_id)):
    """Synchronize local browser project metadata to scoped server storage."""
    return _repository().upsert_project(owner_id, body.external_id, body.name, body.description)


@router.post("/projects/{project_external_id}/papers")
def upload_project_paper(
    project_external_id: str,
    external_id: str = Form(..., max_length=500),
    file: UploadFile = File(...),
    owner_id: str = Depends(required_client_id),
):
    correlation_id = str(uuid4())
    stage = "project_validation"
    repo = None
    path = None
    file_hash = None
    file_preexisted = False
    try:
        repo = _repository()
        project = _project_or_404(repo, owner_id, project_external_id)
        # This is an opaque client-side identifier persisted in PostgreSQL;
        # it is not used in a filesystem path. Accept normal UUIDs and other
        # client ID formats while rejecting blank, oversized, and control-char
        # values that should never be part of an identifier.
        if (
            not external_id
            or not external_id.strip()
            or len(external_id) > _MAX_EXTERNAL_PAPER_ID_LENGTH
            or any(ord(char) < 32 or ord(char) == 127 for char in external_id)
        ):
            raise HTTPException(
                status_code=422,
                detail="The paper identifier must be 1–500 characters and cannot contain control characters.",
            )
        filename = Path((file.filename or "research-paper.pdf").replace("\\", "/")).name
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=415, detail="Only PDF files are supported.")
        stage = "file_read"
        content = file.file.read(MAX_PDF_BYTES + 1)
        file_hash = hashlib.sha256(content).hexdigest()
        file_preexisted = (research_storage_root() / f"{file_hash}.pdf").exists()
        stage = "file_validation_and_storage"
        path, digest = store_research_pdf(filename, content, max_bytes=MAX_PDF_BYTES)
        file_hash = digest
        logger.info("Research PDF upload validated correlation_id=%s stage=%s", correlation_id, stage)
        stage = "database_insert"
        result = repo.create_or_get_paper(project["id"], external_id=external_id, filename=filename,
                                          file_path=str(path), file_hash=digest, file_size=len(content))
        logger.info("Research PDF upload completed correlation_id=%s stage=%s", correlation_id, stage)
        return {**result, "correlation_id": correlation_id}
    except DocumentValidationError as exc:
        status = 413 if "exceeds" in str(exc) else 415
        logger.warning("Research PDF upload rejected correlation_id=%s stage=%s category=%s status=%s",
                       correlation_id, stage, type(exc).__name__, status)
        raise HTTPException(status_code=status, detail=str(exc), headers={"X-Correlation-ID": correlation_id}) from exc
    except HTTPException as exc:
        logger.warning("Research PDF upload rejected correlation_id=%s stage=%s status=%s",
                       correlation_id, stage, exc.status_code)
        exc.headers = {**(exc.headers or {}), "X-Correlation-ID": correlation_id}
        raise
    except SQLAlchemyError as exc:
        if path is not None and not file_preexisted:
            try:
                references = getattr(repo, "file_hash_is_referenced", None)
                if callable(references) and not references(file_hash):
                    path.unlink(missing_ok=True)
            except SQLAlchemyError:
                pass
        logger.error("Research PDF upload failed correlation_id=%s stage=%s category=%s",
                     correlation_id, stage, type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail=f"Could not save the uploaded paper. Retry the upload. Reference: {correlation_id}",
            headers={"X-Correlation-ID": correlation_id},
        ) from exc
    except OSError as exc:
        logger.error("Research PDF upload failed correlation_id=%s stage=%s category=%s",
                     correlation_id, stage, type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail=f"Could not store the uploaded PDF. Retry the upload. Reference: {correlation_id}",
            headers={"X-Correlation-ID": correlation_id},
        ) from exc
    finally:
        try:
            file.file.close()
        except OSError:
            pass


@router.get("/projects/{project_external_id}/papers")
def list_project_papers(project_external_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    return {"items": repo.list_papers(project["id"])}


@router.delete("/projects/{project_external_id}/papers/{paper_id}")
def delete_project_paper(project_external_id: str, paper_id: str,
                         owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    if not repo.delete_paper(project["id"], paper_id):
        raise HTTPException(status_code=404, detail="Paper was not found in this project.")
    return {"status": "removed"}


@router.post("/projects/{project_external_id}/papers/{paper_id}/analysis")
def analyze_project_paper(project_external_id: str, paper_id: str,
                          owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    paper = repo.get_paper(project["id"], paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper was not found in this project.")
    try:
        research_repo, paper_service, _gap, _comparison, _workflow = __import__("api.services.quick_tools", fromlist=["_services"])._services()
        if paper.get("analysis_id"):
            saved = research_repo.get_paper_analysis(paper["analysis_id"])
            if saved:
                return saved
        result = paper_service.analyze(paper["file_path"])
        repo.attach_analysis(paper_id, result.metadata.analysis_id)
        repo.attach_report(project["id"], result.metadata.analysis_id, "paper_analysis")
        return result.model_dump(mode="json")
    except ResearchCoreError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/projects/{project_external_id}/gap-analysis")
def analyze_project_gaps(project_external_id: str, body: ProjectResearchRequest,
                         owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    if len(set(body.paper_ids)) != len(body.paper_ids):
        raise HTTPException(status_code=422, detail="Paper IDs must be distinct.")
    try:
        research_repo, paper_service, gap_service, _comparison, workflow = __import__("api.services.quick_tools", fromlist=["_services"])._services()
        papers = [repo.get_paper(project["id"], paper_id) for paper_id in body.paper_ids]
        if any(paper is None for paper in papers):
            raise HTTPException(status_code=404, detail="A paper was not found in this project.")
        if len(papers) == 1:
            if papers[0].get("analysis_id"):
                result = workflow.discover_gaps_for_saved_paper(papers[0]["analysis_id"], research_repo, body.configuration)
            else:
                result = workflow.analyze_and_discover_gaps(papers[0]["file_path"], body.configuration).model_dump(mode="json")
            if isinstance(result, dict):
                result.setdefault("status", "success")
                if result.get("paper_analysis_id"):
                    repo.attach_analysis(body.paper_ids[0], result["paper_analysis_id"])
                    repo.attach_report(project["id"], result["paper_analysis_id"], "paper_analysis")
                if result.get("gap_report_id"):
                    repo.attach_report(project["id"], result["gap_report_id"], "research_gap")
                return result
        analyses = []
        for paper_id, paper in zip(body.paper_ids, papers):
            saved = research_repo.get_paper_analysis(paper["analysis_id"]) if paper.get("analysis_id") else None
            if saved:
                analysis_data = saved
                analysis_id = paper["analysis_id"]
            else:
                analysis = paper_service.analyze(paper["file_path"])
                analysis_data = analysis.model_dump(mode="json")
                analysis_id = analysis.metadata.analysis_id
            repo.attach_analysis(paper_id, analysis_id)
            repo.attach_report(project["id"], analysis_id, "paper_analysis")
            analyses.append(analysis_data)
        result = gap_service.analyze(analyses, body.configuration)
        repo.attach_report(project["id"], result.metadata.analysis_id, "research_gap")
        return {"status": "success", "paper_analysis_ids": [item["metadata"]["analysis_id"] for item in analyses],
                "gap_report_id": result.metadata.analysis_id, "gap_analysis": result.model_dump(mode="json")}
    except HTTPException:
        raise
    except ResearchCoreError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/projects/{project_external_id}/comparison")
def compare_project_papers(project_external_id: str, body: ProjectResearchRequest,
                          owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    if len(set(body.paper_ids)) < 2:
        raise HTTPException(status_code=422, detail="Select at least two distinct project papers.")
    try:
        _research_repo, paper_service, _gap, comparison_service, _workflow = __import__("api.services.quick_tools", fromlist=["_services"])._services()
        papers = [repo.get_paper(project["id"], paper_id) for paper_id in body.paper_ids]
        if any(paper is None for paper in papers):
            raise HTTPException(status_code=404, detail="A paper was not found in this project.")
        analyses = []
        for paper_id, paper in zip(body.paper_ids, papers):
            saved = _research_repo.get_paper_analysis(paper["analysis_id"]) if paper.get("analysis_id") else None
            if saved:
                analysis_data = saved
                analysis_id = paper["analysis_id"]
            else:
                analysis = paper_service.analyze(paper["file_path"])
                analysis_data = analysis.model_dump(mode="json")
                analysis_id = analysis.metadata.analysis_id
            repo.attach_analysis(paper_id, analysis_id)
            repo.attach_report(project["id"], analysis_id, "paper_analysis")
            analyses.append(analysis_data)
        result = comparison_service.compare(analyses)
        repo.attach_report(project["id"], result.metadata.analysis_id, "comparison")
        return result.model_dump(mode="json")
    except HTTPException:
        raise
    except ResearchCoreError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{project_external_id}/reports")
def list_project_reports(project_external_id: str, report_type: str | None = Query(default=None, pattern="^(paper_analysis|research_gap|comparison)$"),
                         owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    links = repo.get_project_reports(project["id"], report_type)
    from adapters.persistence.postgres_research import PostgresResearchRepository
    from research_core.services.retrieval import AnalysisRetrievalService
    retrieval = AnalysisRetrievalService(PostgresResearchRepository())
    results = []
    for link in links:
        getter = {"paper_analysis": retrieval.get_paper_analysis,
                  "research_gap": retrieval.get_research_gap_report,
                  "comparison": retrieval.get_comparison_report}[link["report_type"]]
        results.append({"report_type": link["report_type"], "result": getter(link["report_id"])})
    return {"items": results}


@router.post("/projects/{project_external_id}/conversations")
def create_conversation(project_external_id: str, body: ConversationCreateRequest,
                        owner_id: str = Depends(required_client_id)):
    if body.web_search_enabled:
        raise HTTPException(status_code=422, detail="Web search is not configured for this server.")
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    return repo.create_conversation(owner_id, project["id"], body.title, web_search_enabled=False)


@router.get("/projects/{project_external_id}/conversations")
def list_conversations(project_external_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    return {"items": repo.list_conversations(owner_id, project["id"])}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, owner_id: str = Depends(required_client_id)):
    result = _repository().get_conversation(owner_id, conversation_id)
    if not result:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return result


@router.patch("/conversations/{conversation_id}")
def patch_conversation(conversation_id: str, body: ConversationUpdateRequest,
                       owner_id: str = Depends(required_client_id)):
    if body.web_search_enabled:
        raise HTTPException(status_code=422, detail="Web search is not configured for this server.")
    result = _repository().update_conversation(owner_id, conversation_id, **body.model_dump(exclude_unset=True))
    if not result:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return result


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, owner_id: str = Depends(required_client_id)):
    if not _repository().archive_conversation(owner_id, conversation_id):
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return {"status": "archived"}


@router.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: str, limit: int = Query(default=100, ge=1, le=500),
                  offset: int = Query(default=0, ge=0), owner_id: str = Depends(required_client_id)):
    messages = _repository().get_messages(owner_id, conversation_id, limit=limit, offset=offset)
    if messages is None:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return {"items": messages, "offset": offset, "limit": limit}


@router.get("/conversations/{conversation_id}/executions/{execution_id}")
def get_execution(conversation_id: str, execution_id: str, owner_id: str = Depends(required_client_id)):
    result = _repository().get_execution(owner_id, conversation_id, execution_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Execution was not found.")
    return result


@router.post("/conversations/{conversation_id}/executions/{execution_id}/cancel")
def cancel_execution(conversation_id: str, execution_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    if not repo.get_execution(owner_id, conversation_id, execution_id):
        raise HTTPException(status_code=404, detail="Execution was not found.")
    with _RUNNING_EXECUTIONS_LOCK:
        cancel_event = _RUNNING_EXECUTIONS.get(execution_id)
    if cancel_event is None:
        raise HTTPException(status_code=409, detail="This execution is no longer running.")
    cancel_event.set()
    return {"execution_id": execution_id, "status": "cancellation_requested"}


@router.post("/projects/{project_external_id}/notes")
def create_note(project_external_id: str, body: ResearchNoteRequest,
                owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    if body.paper_id and not any(p["id"] == body.paper_id for p in repo.list_papers(project["id"])):
        raise HTTPException(status_code=404, detail="Paper was not found in this project.")
    return repo.save_note(owner_id, project["id"], body.content, title=body.title, paper_id=body.paper_id)


@router.get("/projects/{project_external_id}/notes")
def list_notes(project_external_id: str, owner_id: str = Depends(required_client_id)):
    repo = _repository()
    project = _project_or_404(repo, owner_id, project_external_id)
    return {"items": repo.get_notes(owner_id, project["id"])}


@router.post("/conversations/{conversation_id}/chat")
def stream_chat(conversation_id: str, body: ChatRequest,
                owner_id: str = Depends(required_client_id)):
    if os.getenv("RESEARCH_REPOSITORY_BACKEND", "postgres").strip().lower() != "postgres":
        raise HTTPException(status_code=503, detail="Project chat requires the PostgreSQL research repository.")
    repo = _repository()
    conversation = repo.get_conversation(owner_id, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    if body.web_search_enabled or conversation["web_search_enabled"]:
        raise HTTPException(status_code=422, detail="Web search is not configured for this server.")
    if body.client_message_id and repo.get_message_by_client_id(owner_id, conversation_id, body.client_message_id):
        raise HTTPException(status_code=409, detail="This message was already submitted.")
    project = repo.get_project_by_id(owner_id, conversation["project_id"])
    if not project:
        raise HTTPException(status_code=404, detail="Project was not found for this client.")
    user_message = repo.save_message(conversation_id, "user", body.message,
                                     client_message_id=body.client_message_id or str(uuid4()))
    execution_id = repo.save_execution(conversation_id, user_message["id"])
    cancel_event = threading.Event()
    with _RUNNING_EXECUTIONS_LOCK:
        _RUNNING_EXECUTIONS[execution_id] = cancel_event
    recent = repo.get_recent_messages(owner_id, conversation_id, limit=12) or []
    history = [{"role": item["role"], "content": item["content"]} for item in recent if item["id"] != user_message["id"]]

    def events() -> Iterator[str]:
        complete = False
        assistant_parts: list[str] = []
        selected_tools: list[str] = []
        final_status = "completed"
        correlation_id = str(uuid4())
        yield _sse("message_start", {"execution_id": execution_id, "user_message_id": user_message["id"]})
        try:
            from adapters.persistence.postgres_chat import PostgresResearchChatRepository
            with _checkpointer_context() as checkpointer:
                global _CHECKPOINTER_READY
                if not _CHECKPOINTER_READY:
                    with _CHECKPOINTER_SETUP_LOCK:
                        if not _CHECKPOINTER_READY:
                            checkpointer.setup()
                            _CHECKPOINTER_READY = True
                from api.services.research_agent import build_project_agent
                runtime, _chat_repo, context = build_project_agent(
                    owner_id=owner_id, project=project, scope=body.scope,
                    selected_paper_ids=body.selected_paper_ids,
                    web_search_enabled=False, checkpointer=checkpointer,
                )
                for event in runtime.stream(body.message, context=context, history=history, thread_id=conversation_id, cancel_event=cancel_event):
                    if event["event"] == "message_delta":
                        assistant_parts.append(event["data"].get("content", ""))
                    if event["event"] == "message_complete":
                        final_status = event.get("data", {}).get("status", "completed")
                    if event["event"] == "tool_result":
                        selected_tools.append(event["data"].get("tool", ""))
                    if event["event"] != "message_complete":
                        yield _sse(event["event"], {**event.get("data", {}), "execution_id": execution_id})
            answer = "".join(assistant_parts)
            assistant = repo.save_message(conversation_id, "assistant", answer, status=final_status,
                                          metadata={"execution_id": execution_id})
            repo.finish_execution(execution_id, assistant_message_id=assistant["id"],
                                  status=final_status, selected_tools=selected_tools)
            complete = True
            yield _sse("message_complete", {"execution_id": execution_id, "message_id": assistant["id"], "content": answer, "status": final_status})
        except GeneratorExit:
            repo.finish_execution(execution_id, status="cancelled", selected_tools=selected_tools)
            raise
        except Exception as exc:
            logger.exception("Research chat execution failed correlation_id=%s", correlation_id)
            assistant = repo.save_message(conversation_id, "assistant", "The research request could not be completed. Please retry.", status="failed",
                                          metadata={"execution_id": execution_id, "correlation_id": correlation_id})
            repo.finish_execution(execution_id, assistant_message_id=assistant["id"], status="failed", error_code="AGENT_EXECUTION_FAILED", selected_tools=selected_tools)
            yield _sse("error", {"execution_id": execution_id, "code": "AGENT_EXECUTION_FAILED", "message": "The research request could not be completed.", "correlation_id": correlation_id})
        finally:
            with _RUNNING_EXECUTIONS_LOCK:
                _RUNNING_EXECUTIONS.pop(execution_id, None)
            if not complete:
                # A disconnect may close the generator without entering except.
                pass

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no",
    })
