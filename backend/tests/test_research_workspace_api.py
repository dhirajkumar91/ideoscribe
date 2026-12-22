import asyncio
from io import BytesIO
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from sqlalchemy.exc import OperationalError

import api.routes.research_workspace as workspace
from api.schemas.research_workspace import ChatRequest, ConversationCreateRequest, ProjectSyncRequest


class ProjectRepo:
    def __init__(self): self.calls = []
    def upsert_project(self, owner, external, name, description):
        self.calls.append((owner, external, name, description))
        return {"external_id": external, "name": name}
    def get_project(self, owner, external):
        return {"id": "internal-project", "external_id": external, "name": "Project"} if owner == "client-12345678" else None
    def create_conversation(self, owner, project, title, web_search_enabled):
        return {"id": "conversation-id", "project_id": project, "title": title, "web_search_enabled": web_search_enabled}


class UploadRepo(ProjectRepo):
    def __init__(self): self.uploads = []
    def create_or_get_paper(self, project_id, **fields):
        record = {"id": f"paper-{len(self.uploads) + 1}", **fields}
        self.uploads.append(record)
        return record
    def file_hash_is_referenced(self, _digest): return False


def _upload(filename, content):
    return UploadFile(filename=filename, file=BytesIO(content))


def test_workspace_upload_accepts_single_and_multiple_pdf_files(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path))
    repo = UploadRepo()
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    first = workspace.upload_project_paper("browser-project", "paper-a", _upload("a.pdf", b"%PDF-1.7 a"), "client-12345678")
    second = workspace.upload_project_paper("browser-project", "paper-b", _upload("b.pdf", b"%PDF-1.7 b"), "client-12345678")
    assert first["id"] == "paper-1" and second["id"] == "paper-2"
    assert first["correlation_id"]
    assert len(repo.uploads) == 2
    assert all(item["file_path"].startswith("workspace/") for item in repo.uploads)
    assert len(list(tmp_path.glob("*.pdf"))) == 2


def test_workspace_upload_enforces_project_owner_before_writing_file(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(workspace, "_repository", lambda: UploadRepo())
    with pytest.raises(HTTPException) as caught:
        workspace.upload_project_paper("browser-project", "paper-a", _upload("a.pdf", b"%PDF-1.7 a"), "other-client-123")
    assert caught.value.status_code == 404
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("content", "max_bytes", "expected_status"), [
    (b"not a PDF", 50 * 1024 * 1024, 415),
    (b"%PDF-1.7 oversized", 5, 413),
])
def test_workspace_upload_rejects_invalid_and_oversized_pdfs(monkeypatch, tmp_path, content, max_bytes, expected_status):
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(workspace, "MAX_PDF_BYTES", max_bytes)
    monkeypatch.setattr(workspace, "_repository", lambda: UploadRepo())
    with pytest.raises(HTTPException) as caught:
        workspace.upload_project_paper("browser-project", "paper-a", _upload("a.pdf", content), "client-12345678")
    assert caught.value.status_code == expected_status
    assert caught.value.headers["X-Correlation-ID"]
    assert list(tmp_path.glob("*.pdf")) == []


def test_workspace_upload_database_failure_cleans_unreferenced_file(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path))
    class BrokenRepo(UploadRepo):
        def create_or_get_paper(self, *_args, **_kwargs):
            raise OperationalError("insert", {}, RuntimeError("database unavailable"))
    monkeypatch.setattr(workspace, "_repository", lambda: BrokenRepo())
    with pytest.raises(HTTPException) as caught:
        workspace.upload_project_paper("browser-project", "paper-a", _upload("a.pdf", b"%PDF-1.7 a"), "client-12345678")
    assert caught.value.status_code == 503
    assert caught.value.headers["X-Correlation-ID"]
    assert list(tmp_path.glob("*.pdf")) == []


def test_project_sync_uses_client_scoped_owner(monkeypatch):
    repo = ProjectRepo()
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    result = workspace.sync_project(ProjectSyncRequest(external_id="browser-project", name="My project"), "client-12345678")
    assert result["external_id"] == "browser-project"
    assert repo.calls == [("client-12345678", "browser-project", "My project", "")]


def test_conversation_creation_checks_project_owner_and_blocks_unavailable_web_search(monkeypatch):
    repo = ProjectRepo()
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    result = workspace.create_conversation("project-id", ConversationCreateRequest(), "client-12345678")
    assert result["project_id"] == "internal-project"
    with pytest.raises(HTTPException) as denied:
        workspace.create_conversation("project-id", ConversationCreateRequest(), "another-client-123")
    assert denied.value.status_code == 404
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "false")
    with pytest.raises(HTTPException) as no_web:
        workspace.create_conversation("project-id", ConversationCreateRequest(web_search_enabled=True), "client-12345678")
    assert no_web.value.status_code == 422
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    with_web = workspace.create_conversation("project-id", ConversationCreateRequest(web_search_enabled=True), "client-12345678")
    assert with_web["web_search_enabled"] is True


def test_general_conversation_creation_and_listing_are_project_independent(monkeypatch):
    class GeneralRepo:
        def __init__(self): self.created = None
        def create_conversation(self, owner, project_id, title, web_search_enabled, **kwargs):
            self.created = (owner, project_id, kwargs.get("scope"), kwargs.get("selected_paper_ids"))
            return {"id": "general-id", "project_id": None, "scope": "general"}
        def list_conversations(self, owner, project_id):
            assert owner == "client-12345678" and project_id is None
            return [{"id": "general-id", "scope": "general"}]
    repo = GeneralRepo()
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    created = workspace.create_general_conversation(ConversationCreateRequest(), "client-12345678")
    listed = workspace.list_general_conversations("client-12345678")
    assert created["project_id"] is None
    assert repo.created == ("client-12345678", None, "general", [])
    assert listed["items"][0]["id"] == "general-id"


def test_chat_sse_persists_user_and_assistant_messages_and_streams_events(monkeypatch):
    class Repo(ProjectRepo):
        def __init__(self): self.saved = []; self.finished = []
        def get_conversation(self, owner, conversation):
            return {"id": conversation, "project_id": "internal-project", "web_search_enabled": False}
        def get_project_by_id(self, owner, project):
            return {"id": project, "external_id": "browser-project", "name": "Project"}
        def get_message_by_client_id(self, *args): return None
        def save_message(self, conversation, role, content, **kwargs):
            row = {"id": f"{role}-message", "role": role, "content": content}
            self.saved.append(row)
            return row
        def save_execution(self, *args): return "execution-id"
        def get_recent_messages(self, *args, **kwargs): return []
        def finish_execution(self, *args, **kwargs): self.finished.append(kwargs)

    repo = Repo()
    monkeypatch.setattr(workspace, "_repository", lambda: repo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))

    class Runtime:
        def stream(self, *args, **kwargs):
            yield {"event": "tool_start", "data": {"tool": "compare_research_papers"}}
            yield {"event": "message_delta", "data": {"content": "Compared papers."}}
            yield {"event": "message_complete", "data": {"content": "Compared papers.", "status": "completed"}}

    def build_project_agent(**kwargs):
        return Runtime(), repo, {"papers": []}

    import api.services.research_agent as agent_service
    monkeypatch.setattr(agent_service, "build_project_agent", build_project_agent)
    monkeypatch.setattr(workspace, "_CHECKPOINTER_READY", True)
    response = workspace.stream_chat("conversation-id", ChatRequest(message="Compare the papers", client_message_id="client-msg-1"), "client-12345678")

    async def read_body():
        parts = [part async for part in response.body_iterator]
        return "".join(part.decode() if isinstance(part, bytes) else part for part in parts)

    body = asyncio.run(read_body())
    assert "event: tool_start" in body
    assert "event: message_delta" in body
    assert "Compared papers." in body
    assert [message["role"] for message in repo.saved] == ["user", "assistant"]
    assert repo.finished[0]["status"] == "completed"


def test_chat_rejects_cross_owner_conversation_before_saving(monkeypatch):
    class Repo(ProjectRepo):
        def get_conversation(self, owner, conversation): return None
        def save_message(self, *args, **kwargs): pytest.fail("must not persist an unauthorized message")
    monkeypatch.setattr(workspace, "_repository", lambda: Repo())
    with pytest.raises(HTTPException) as denied:
        workspace.stream_chat("foreign-conversation", ChatRequest(message="hello"), "client-12345678")
    assert denied.value.status_code == 404


def test_general_chat_stream_never_loads_project_context(monkeypatch):
    class GeneralRepo:
        def get_conversation(self, owner, conversation):
            return {"id": conversation, "project_id": None, "scope": "general",
                    "selected_paper_ids": [], "web_search_enabled": False}
        def get_message_by_client_id(self, *args): return None
        def save_message(self, conversation, role, content, **kwargs):
            return {"id": f"{role}-message", "role": role, "content": content}
        def save_execution(self, *args): return "execution-id"
        def get_recent_messages(self, *args, **kwargs): return []
        def finish_execution(self, *args, **kwargs): pass

    captured = {}
    class Runtime:
        def stream(self, message, **kwargs):
            captured.update(kwargs)
            yield {"event": "message_delta", "data": {"content": "General answer."}}
            yield {"event": "message_complete", "data": {"content": "General answer.", "status": "completed"}}

    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "postgres")
    monkeypatch.setattr(workspace, "_repository", GeneralRepo)
    monkeypatch.setattr(workspace, "_checkpointer_context", lambda: nullcontext(SimpleNamespace(setup=lambda: None)))
    monkeypatch.setattr(workspace, "_CHECKPOINTER_READY", True)
    import api.services.research_agent as agent_service
    monkeypatch.setattr(agent_service, "build_general_agent", lambda **kwargs: Runtime())

    response = workspace.stream_chat("general-id", ChatRequest(message="Compare recent database papers"), "client-12345678")
    async def read_body():
        return "".join([
            part.decode() if isinstance(part, bytes) else part
            async for part in response.body_iterator
        ])
    body = asyncio.run(read_body())

    assert captured["context"] == {}
    assert "event: message_delta" in body
    assert "General answer." in body
