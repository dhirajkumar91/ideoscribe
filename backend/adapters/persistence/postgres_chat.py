"""Owner-scoped persistence for research workspace/chat records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select, text

from database.models import (
    ResearchAgentExecution, ResearchChatMessage, ResearchConversation,
    ResearchNote, ResearchProject, ResearchProjectPaper, ResearchProjectReport,
)
from database.session import SessionLocal


def _uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _project_payload(project):
    return {"id": str(project.id), "external_id": project.external_id, "name": project.name,
            "description": project.description, "created_at": project.created_at.isoformat()}


def _message_payload(message):
    return {"id": str(message.id), "role": message.role, "content": message.content,
            "status": message.status, "metadata": message.metadata_json or {}, "created_at": message.created_at.isoformat()}


class PostgresResearchChatRepository:
    def upsert_project(self, owner_id: str, external_id: str, name: str, description: str = "") -> dict[str, Any]:
        with SessionLocal.begin() as session:
            session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"research-project:{owner_id}:{external_id}"})
            row = session.scalar(select(ResearchProject).where(
                ResearchProject.owner_id == owner_id, ResearchProject.external_id == external_id))
            if row is None:
                row = ResearchProject(owner_id=owner_id, external_id=external_id, name=name, description=description)
                session.add(row)
            else:
                row.name, row.description = name, description
            session.flush()
            return _project_payload(row)

    def get_project(self, owner_id: str, external_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchProject).where(
                ResearchProject.owner_id == owner_id, ResearchProject.external_id == external_id))
            return _project_payload(row) if row else None

    def get_project_by_id(self, owner_id: str, project_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchProject).where(
                ResearchProject.owner_id == owner_id, ResearchProject.id == _uuid(project_id)))
            return _project_payload(row) if row else None

    def create_or_get_paper(self, project_id: str, *, external_id: str, filename: str, file_path: str, file_hash: str, file_size: int):
        with SessionLocal.begin() as session:
            project_uuid = _uuid(project_id)
            session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"research-paper:{project_id}:{file_hash}"})
            row = session.scalar(select(ResearchProjectPaper).where(
                ResearchProjectPaper.project_id == project_uuid,
                ResearchProjectPaper.external_id == external_id))
            if row is not None and row.file_hash == file_hash:
                return self._paper_payload(row)
            if row is not None:
                same_file = session.scalar(select(ResearchProjectPaper).where(
                    ResearchProjectPaper.project_id == project_uuid,
                    ResearchProjectPaper.file_hash == file_hash,
                    ResearchProjectPaper.id != row.id))
                if same_file is not None:
                    return self._paper_payload(same_file)
                # A retry may reuse the client external ID for a replaced PDF.
                # Clear its analysis pointer so old results cannot masquerade
                # as analysis of the replacement document.
                row.filename = filename
                row.file_path = file_path
                row.file_hash = file_hash
                row.file_size = file_size
                row.analysis_report_id = None
                row.status = "uploaded"
                session.flush()
                return self._paper_payload(row)
            if row is None:
                row = session.scalar(select(ResearchProjectPaper).where(
                    ResearchProjectPaper.project_id == project_uuid,
                    ResearchProjectPaper.file_hash == file_hash))
            if row is None:
                row = ResearchProjectPaper(project_id=project_uuid, external_id=external_id,
                    filename=filename, file_path=file_path, file_hash=file_hash, file_size=file_size)
                session.add(row)
                session.flush()
            return self._paper_payload(row)

    @staticmethod
    def _paper_payload(row):
        return {"id": str(row.id), "external_id": row.external_id, "filename": row.filename,
            "file_hash": row.file_hash, "file_size": row.file_size, "status": row.status,
            "analysis_id": str(row.analysis_report_id) if row.analysis_report_id else None,
            "created_at": row.created_at.isoformat() if row.created_at else None}

    def list_papers(self, project_id: str):
        with SessionLocal() as session:
            rows = session.scalars(select(ResearchProjectPaper).where(
                ResearchProjectPaper.project_id == _uuid(project_id)).order_by(ResearchProjectPaper.created_at)).all()
            return [self._paper_payload(row) for row in rows]

    def list_paper_records(self, project_id: str):
        with SessionLocal() as session:
            rows = session.scalars(select(ResearchProjectPaper).where(
                ResearchProjectPaper.project_id == _uuid(project_id)).order_by(ResearchProjectPaper.created_at)).all()
            return [{**self._paper_payload(row), "file_path": row.file_path} for row in rows]

    def file_hash_is_referenced(self, file_hash: str) -> bool:
        with SessionLocal() as session:
            return session.scalar(select(ResearchProjectPaper.id).where(
                ResearchProjectPaper.file_hash == file_hash).limit(1)) is not None

    def get_paper(self, project_id: str, paper_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchProjectPaper).where(
                ResearchProjectPaper.project_id == _uuid(project_id), ResearchProjectPaper.id == _uuid(paper_id)))
            if row is None:
                return None
            return {**self._paper_payload(row), "file_path": row.file_path}

    def delete_paper(self, project_id: str, paper_id: str) -> bool:
        with SessionLocal.begin() as session:
            row = session.scalar(select(ResearchProjectPaper).where(
                ResearchProjectPaper.project_id == _uuid(project_id),
                ResearchProjectPaper.id == _uuid(paper_id)))
            if row is None:
                return False
            if row.analysis_report_id:
                session.query(ResearchProjectReport).filter(
                    ResearchProjectReport.project_id == row.project_id,
                    ResearchProjectReport.report_id == row.analysis_report_id,
                    ResearchProjectReport.report_type == "paper_analysis").delete(synchronize_session=False)
            session.delete(row)
            return True

    def attach_analysis(self, paper_id: str, analysis_id: str):
        with SessionLocal.begin() as session:
            row = session.get(ResearchProjectPaper, _uuid(paper_id))
            if row:
                row.analysis_report_id = _uuid(analysis_id)
                row.status = "analyzed"

    def attach_report(self, project_id: str, report_id: str, report_type: str):
        with SessionLocal.begin() as session:
            row = session.scalar(select(ResearchProjectReport).where(
                ResearchProjectReport.project_id == _uuid(project_id),
                ResearchProjectReport.report_id == _uuid(report_id)))
            if row is None:
                session.add(ResearchProjectReport(project_id=_uuid(project_id), report_id=_uuid(report_id), report_type=report_type))

    def project_owns_analysis(self, project_id: str, analysis_id: str) -> bool:
        with SessionLocal() as session:
            return session.scalar(select(ResearchProjectPaper.id).where(
                ResearchProjectPaper.project_id == _uuid(project_id),
                ResearchProjectPaper.analysis_report_id == _uuid(analysis_id))) is not None

    def project_owns_report(self, project_id: str, report_id: str) -> bool:
        with SessionLocal() as session:
            return session.scalar(select(ResearchProjectReport.id).where(
                ResearchProjectReport.project_id == _uuid(project_id),
                ResearchProjectReport.report_id == _uuid(report_id))) is not None

    def get_project_reports(self, project_id: str, report_type: str | None = None):
        with SessionLocal() as session:
            statement = select(ResearchProjectReport).where(ResearchProjectReport.project_id == _uuid(project_id))
            if report_type:
                statement = statement.where(ResearchProjectReport.report_type == report_type)
            rows = session.scalars(statement.order_by(ResearchProjectReport.created_at.desc())).all()
            return [{"report_id": str(row.report_id), "report_type": row.report_type} for row in rows]

    def create_conversation(self, owner_id: str, project_id: str | None = None, title: str = "Research conversation", web_search_enabled: bool = False, *, scope: str | None = None, selected_paper_ids: list[str] | None = None):
        conversation_scope = scope or ("project" if project_id else "general")
        if conversation_scope not in {"general", "project", "selected"}:
            raise ValueError("Invalid conversation scope")
        if (conversation_scope == "general") != (project_id is None):
            raise ValueError("General conversations have no project; project scopes require one")
        with SessionLocal.begin() as session:
            row = ResearchConversation(owner_id=owner_id, project_id=_uuid(project_id) if project_id else None,
                scope=conversation_scope, selected_paper_ids=selected_paper_ids or [],
                title=title[:200], web_search_enabled=web_search_enabled)
            session.add(row)
            session.flush()
            return {"id": str(row.id), "project_id": str(row.project_id) if row.project_id else None,
                    "scope": row.scope, "selected_paper_ids": row.selected_paper_ids or [], "title": row.title,
                    "web_search_enabled": row.web_search_enabled, "created_at": row.created_at.isoformat()}

    def get_conversation(self, owner_id: str, conversation_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchConversation).where(
                ResearchConversation.owner_id == owner_id, ResearchConversation.id == _uuid(conversation_id),
                ResearchConversation.archived_at.is_(None)))
            if row is None:
                return None
            return {"id": str(row.id), "project_id": str(row.project_id) if row.project_id else None,
                    "scope": row.scope, "selected_paper_ids": row.selected_paper_ids or [], "title": row.title,
                    "web_search_enabled": row.web_search_enabled,
                    "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
                    "gap_version_id": str(row.gap_version_id) if row.gap_version_id else None,
                    "updated_at": row.updated_at.isoformat()}

    def list_conversations(self, owner_id: str, project_id: str | None = None):
        with SessionLocal() as session:
            statement = select(ResearchConversation).where(ResearchConversation.owner_id == owner_id)
            statement = statement.where(ResearchConversation.project_id.is_(None) if project_id is None else ResearchConversation.project_id == _uuid(project_id))
            rows = session.scalars(statement.where(
                ResearchConversation.archived_at.is_(None)).order_by(ResearchConversation.updated_at.desc())).all()
            return [{"id": str(row.id), "project_id": str(row.project_id) if row.project_id else None,
                     "scope": row.scope, "selected_paper_ids": row.selected_paper_ids or [],
                     "title": row.title, "web_search_enabled": row.web_search_enabled,
                     "research_gap_id": str(row.research_gap_id) if row.research_gap_id else None,
                     "gap_version_id": str(row.gap_version_id) if row.gap_version_id else None,
                     "updated_at": row.updated_at.isoformat()} for row in rows]

    def update_conversation(self, owner_id: str, conversation_id: str, **changes):
        with SessionLocal.begin() as session:
            row = session.scalar(select(ResearchConversation).where(
                ResearchConversation.owner_id == owner_id, ResearchConversation.id == _uuid(conversation_id)))
            if not row:
                return None
            if "title" in changes and changes["title"] is not None:
                row.title = changes["title"][:200]
            if "web_search_enabled" in changes and changes["web_search_enabled"] is not None:
                row.web_search_enabled = bool(changes["web_search_enabled"])
            row.updated_at = datetime.now(timezone.utc)
            return {"id": str(row.id), "title": row.title, "web_search_enabled": row.web_search_enabled}

    def archive_conversation(self, owner_id: str, conversation_id: str):
        with SessionLocal.begin() as session:
            row = session.scalar(select(ResearchConversation).where(
                ResearchConversation.owner_id == owner_id, ResearchConversation.id == _uuid(conversation_id)))
            if row is None:
                return False
            row.archived_at = datetime.now(timezone.utc)
            return True

    def get_messages(self, owner_id: str, conversation_id: str, *, limit: int = 100, offset: int = 0):
        with SessionLocal() as session:
            authorized = session.scalar(select(ResearchConversation.id).where(
                ResearchConversation.owner_id == owner_id, ResearchConversation.id == _uuid(conversation_id),
                ResearchConversation.archived_at.is_(None)))
            if authorized is None:
                return None
            rows = session.scalars(select(ResearchChatMessage).where(
                ResearchChatMessage.conversation_id == _uuid(conversation_id)).order_by(
                ResearchChatMessage.created_at).offset(offset).limit(limit)).all()
            return [_message_payload(row) for row in rows]

    def get_recent_messages(self, owner_id: str, conversation_id: str, *, limit: int = 12):
        with SessionLocal() as session:
            authorized = session.scalar(select(ResearchConversation.id).where(
                ResearchConversation.owner_id == owner_id, ResearchConversation.id == _uuid(conversation_id),
                ResearchConversation.archived_at.is_(None)))
            if authorized is None:
                return None
            rows = session.scalars(select(ResearchChatMessage).where(
                ResearchChatMessage.conversation_id == _uuid(conversation_id)).order_by(
                desc(ResearchChatMessage.created_at)).limit(limit)).all()
            return [_message_payload(row) for row in reversed(rows)]

    def get_message_by_client_id(self, owner_id: str, conversation_id: str, client_message_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchChatMessage).join(
                ResearchConversation, ResearchConversation.id == ResearchChatMessage.conversation_id).where(
                ResearchConversation.owner_id == owner_id,
                ResearchConversation.id == _uuid(conversation_id),
                ResearchConversation.archived_at.is_(None),
                ResearchChatMessage.client_message_id == client_message_id))
            return _message_payload(row) if row else None

    def save_message(self, conversation_id: str, role: str, content: str, *, status="completed", metadata=None, client_message_id=None):
        with SessionLocal.begin() as session:
            conv_id = _uuid(conversation_id)
            if client_message_id:
                existing = session.scalar(select(ResearchChatMessage).where(
                    ResearchChatMessage.conversation_id == conv_id,
                    ResearchChatMessage.client_message_id == client_message_id))
                if existing:
                    return _message_payload(existing)
            row = ResearchChatMessage(conversation_id=conv_id, role=role, content=content,
                status=status, metadata_json=metadata or {}, client_message_id=client_message_id)
            session.add(row)
            session.flush()
            return _message_payload(row)

    def save_execution(self, conversation_id: str, user_message_id: str):
        with SessionLocal.begin() as session:
            row = ResearchAgentExecution(conversation_id=_uuid(conversation_id), user_message_id=_uuid(user_message_id))
            session.add(row)
            session.flush()
            return str(row.id)

    def finish_execution(self, execution_id: str, *, assistant_message_id=None, status="completed", error_code=None, selected_tools=None):
        with SessionLocal.begin() as session:
            row = session.get(ResearchAgentExecution, _uuid(execution_id))
            if row:
                row.assistant_message_id = _uuid(assistant_message_id) if assistant_message_id else None
                row.status = status
                row.error_code = error_code
                row.selected_tools = selected_tools or []
                row.completed_at = datetime.now(timezone.utc)

    def get_execution(self, owner_id: str, conversation_id: str, execution_id: str):
        with SessionLocal() as session:
            row = session.scalar(select(ResearchAgentExecution).join(
                ResearchConversation, ResearchConversation.id == ResearchAgentExecution.conversation_id).where(
                ResearchConversation.owner_id == owner_id,
                ResearchAgentExecution.conversation_id == _uuid(conversation_id),
                ResearchAgentExecution.id == _uuid(execution_id)))
            if row is None:
                return None
            return {"id": str(row.id), "status": row.status, "error_code": row.error_code,
                    "selected_tools": row.selected_tools or [], "started_at": row.started_at.isoformat(),
                    "completed_at": row.completed_at.isoformat() if row.completed_at else None}

    def save_note(self, owner_id: str, project_id: str, content: str, *, title="Research note", paper_id=None):
        import hashlib
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        with SessionLocal.begin() as session:
            existing = session.scalar(select(ResearchNote).where(
                ResearchNote.owner_id == owner_id, ResearchNote.project_id == _uuid(project_id),
                ResearchNote.content_hash == digest))
            if existing:
                return {"id": str(existing.id), "title": existing.title, "content": existing.content}
            row = ResearchNote(owner_id=owner_id, project_id=_uuid(project_id), paper_id=_uuid(paper_id) if paper_id else None,
                title=title[:200], content=content, content_hash=digest)
            session.add(row)
            session.flush()
            return {"id": str(row.id), "title": row.title, "content": row.content}

    def get_notes(self, owner_id: str, project_id: str):
        with SessionLocal() as session:
            rows = session.scalars(select(ResearchNote).where(
                ResearchNote.owner_id == owner_id, ResearchNote.project_id == _uuid(project_id)).order_by(ResearchNote.created_at.desc())).all()
            return [{"id": str(row.id), "title": row.title, "content": row.content, "paper_id": str(row.paper_id) if row.paper_id else None} for row in rows]

    def prepare_chat_turn(
        self,
        owner_id: str,
        conversation_id: str,
        *,
        message: str,
        client_message_id: str | None = None,
        history_limit: int = 12,
        fetch_history: bool = True,
        web_search_configured: bool = True,
    ) -> dict[str, Any]:
        """Authorize conversation + project, persist user message + execution, and load history in ONE DB transaction."""
        conv_uuid = _uuid(conversation_id)
        with SessionLocal.begin() as session:
            conv_row = session.scalar(
                select(ResearchConversation).where(
                    ResearchConversation.owner_id == owner_id,
                    ResearchConversation.id == conv_uuid,
                    ResearchConversation.archived_at.is_(None),
                )
            )
            if conv_row is None:
                return {"found": False}

            conversation = {
                "id": str(conv_row.id),
                "project_id": str(conv_row.project_id) if conv_row.project_id else None,
                "scope": conv_row.scope,
                "selected_paper_ids": conv_row.selected_paper_ids or [],
                "title": conv_row.title,
                "web_search_enabled": conv_row.web_search_enabled,
                "research_gap_id": str(conv_row.research_gap_id) if conv_row.research_gap_id else None,
                "gap_version_id": str(conv_row.gap_version_id) if conv_row.gap_version_id else None,
                "updated_at": conv_row.updated_at.isoformat(),
            }

            if conv_row.web_search_enabled and not web_search_configured:
                return {"found": True, "web_search_unconfigured": True, "conversation": conversation}

            project = None
            if conv_row.scope != "general":
                if conv_row.project_id is None:
                    return {"found": True, "conversation": conversation, "project": None}
                proj_row = session.scalar(
                    select(ResearchProject).where(
                        ResearchProject.owner_id == owner_id,
                        ResearchProject.id == conv_row.project_id,
                    )
                )
                if proj_row is None:
                    return {"found": True, "conversation": conversation, "project": None}
                project = _project_payload(proj_row)

            if client_message_id:
                existing = session.scalar(
                    select(ResearchChatMessage).where(
                        ResearchChatMessage.conversation_id == conv_uuid,
                        ResearchChatMessage.client_message_id == client_message_id,
                    )
                )
                if existing is not None:
                    return {
                        "found": True,
                        "conflict": True,
                        "conversation": conversation,
                        "project": project,
                    }

            user_row = ResearchChatMessage(
                conversation_id=conv_uuid,
                role="user",
                content=message,
                status="completed",
                metadata_json={},
                client_message_id=client_message_id,
            )
            session.add(user_row)
            session.flush()

            exec_row = ResearchAgentExecution(
                conversation_id=conv_uuid,
                user_message_id=user_row.id,
            )
            session.add(exec_row)
            session.flush()

            history: list[dict[str, str]] = []
            queries = 3 + (1 if conv_row.scope != "general" else 0) + (1 if client_message_id else 0)
            if fetch_history and history_limit > 0:
                recent_rows = session.scalars(
                    select(ResearchChatMessage)
                    .where(
                        ResearchChatMessage.conversation_id == conv_uuid,
                        ResearchChatMessage.id != user_row.id,
                    )
                    .order_by(desc(ResearchChatMessage.created_at))
                    .limit(history_limit)
                ).all()
                history = [
                    {"role": row.role, "content": row.content}
                    for row in reversed(recent_rows)
                ]
                queries += 1

            return {
                "found": True,
                "conflict": False,
                "conversation": conversation,
                "project": project,
                "user_message": _message_payload(user_row),
                "execution_id": str(exec_row.id),
                "history": history,
                "db_query_count": queries,
            }

    def complete_chat_turn(
        self,
        conversation_id: str,
        execution_id: str,
        *,
        content: str,
        status: str = "completed",
        metadata: dict[str, Any] | None = None,
        error_code: str | None = None,
        selected_tools: list[str] | None = None,
    ) -> dict[str, Any]:
        """Persist assistant message and finalize execution record in ONE atomic DB transaction."""
        conv_uuid = _uuid(conversation_id)
        exec_uuid = _uuid(execution_id)
        with SessionLocal.begin() as session:
            assistant_row = ResearchChatMessage(
                conversation_id=conv_uuid,
                role="assistant",
                content=content,
                status=status,
                metadata_json=metadata or {},
            )
            session.add(assistant_row)
            session.flush()

            exec_row = session.get(ResearchAgentExecution, exec_uuid)
            if exec_row is not None:
                exec_row.assistant_message_id = assistant_row.id
                exec_row.status = status
                exec_row.error_code = error_code
                exec_row.selected_tools = selected_tools or []
                exec_row.completed_at = datetime.now(timezone.utc)
            return {"assistant_message": _message_payload(assistant_row), "db_query_count": 2}
