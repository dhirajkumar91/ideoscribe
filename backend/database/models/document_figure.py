import uuid

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)

from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from pgvector.sqlalchemy import Vector

from database.base import Base


class DocumentFigure(Base):
    """
    A figure (chart, graph, diagram, equation image or photo) cropped from a
    document page. Searched alongside chunks and tables through its
    search_text (caption + referencing sentences + description + data).
    """

    __tablename__ = "document_figures"

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "figure_index",
            name="uq_document_figures_document_index",
        ),
        CheckConstraint(
            "figure_index > 0",
            name="ck_document_figures_figure_index",
        ),
        CheckConstraint(
            "page_number > 0",
            name="ck_document_figures_page_number",
        ),
        Index(
            "ix_document_figures_document_id",
            "document_id",
        ),
        Index(
            "ix_document_figures_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={
                "m": 16,
                "ef_construction": 64,
            },
            postgresql_ops={
                "embedding": "vector_cosine_ops",
            },
        ),
        Index(
            "ix_document_figures_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Order of the figure within the document (1-based).
    figure_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Number from the caption ("Figure 3" -> 3), when one was found.
    figure_number: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    page_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # {"x0", "y0", "x1", "y1"} in PDF points on page_number.
    bbox: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    # File name inside FIGURE_STORAGE_DIR; never exposed through the API.
    image_path: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    image_width: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    image_height: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # sha256 of the PNG bytes; model outputs are cached by this value.
    image_hash: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # bar_chart | line_chart | pie_chart | scatter_plot | diagram_flowchart |
    # architecture | equation | photo_or_medical_image | other
    figure_type: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default="other",
    )

    caption: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Body sentences that cite the figure ("as shown in Fig. 3"), one per line.
    referenced_by: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Chart-derived data: always approximate, see method / confidence.
    data_json: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    latex: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # How figure_type / description / data were produced, e.g.
    # "pymupdf+caption_keywords".
    method: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    # extracted | failed | pending_analysis | analyzed
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default="extracted",
    )

    error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # Text used for embeddings and full-text search.
    search_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english'::regconfig, coalesce(search_text, ''))",
            persisted=True,
        ),
        nullable=False,
    )

    # Null when the figure has no searchable text or embedding failed; such
    # figures are still listed for their document but not retrieved
    # semantically.
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(768),
        nullable=True,
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
