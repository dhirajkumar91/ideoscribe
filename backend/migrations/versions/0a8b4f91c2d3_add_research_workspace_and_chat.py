"""Add server-owned research workspace papers, reports, and chat records."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0a8b4f91c2d3"
down_revision: Union[str, Sequence[str], None] = "f3a8c1d2e4b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "external_id", name="uq_research_project_owner_external"),
    )
    op.create_index("ix_research_projects_owner_id", "research_projects", ["owner_id"])
    op.create_table(
        "research_project_papers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_id", sa.String(500), nullable=False),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="uploaded"),
        sa.Column("analysis_report_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_reports.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "external_id", name="uq_research_paper_project_external"),
        sa.UniqueConstraint("project_id", "file_hash", name="uq_research_paper_project_hash"),
    )
    op.create_index("ix_research_project_papers_project_created", "research_project_papers", ["project_id", "created_at"])
    op.create_table(
        "research_project_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analysis_reports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("report_type", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("project_id", "report_id", name="uq_research_project_report"),
    )
    op.create_table(
        "research_conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False, server_default="Research conversation"),
        sa.Column("web_search_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_research_conversations_owner_id", "research_conversations", ["owner_id"])
    op.create_index("ix_research_conversations_project_updated", "research_conversations", ["project_id", "updated_at"])
    op.create_table(
        "research_chat_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_message_id", sa.String(128), nullable=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="completed"),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("conversation_id", "client_message_id", name="uq_research_message_client_id"),
    )
    op.create_index("ix_research_chat_messages_conversation_created", "research_chat_messages", ["conversation_id", "created_at"])
    op.create_table(
        "research_agent_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assistant_message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_chat_messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("selected_tools", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("execution_metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_research_agent_executions_conversation", "research_agent_executions", ["conversation_id", "started_at"])
    op.create_table(
        "research_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("paper_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("research_project_papers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(200), nullable=False, server_default="Research note"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "project_id", "content_hash", name="uq_research_note_owner_project_hash"),
    )
    op.create_index("ix_research_notes_owner_id", "research_notes", ["owner_id"])
    op.create_index("ix_research_notes_project_created", "research_notes", ["project_id", "created_at"])


def downgrade() -> None:
    for table, index in [
        ("research_notes", "ix_research_notes_project_created"),
        ("research_notes", "ix_research_notes_owner_id"),
        ("research_agent_executions", "ix_research_agent_executions_conversation"),
        ("research_chat_messages", "ix_research_chat_messages_conversation_created"),
        ("research_conversations", "ix_research_conversations_project_updated"),
        ("research_conversations", "ix_research_conversations_owner_id"),
        ("research_project_papers", "ix_research_project_papers_project_created"),
        ("research_projects", "ix_research_projects_owner_id"),
    ]:
        op.drop_index(index, table_name=table)
    for table in ["research_notes", "research_agent_executions", "research_chat_messages", "research_conversations", "research_project_reports", "research_project_papers", "research_projects"]:
        op.drop_table(table)
