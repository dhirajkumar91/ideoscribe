"""
Document ingestion pipeline: one PDF -> pages, chunks, tables and figures
with embeddings, stored in PostgreSQL/pgvector.

The pipeline is a LangGraph ``StateGraph``. Each stage is one node that reads
what earlier stages put in the shared :class:`IngestionState` and adds its
own output::

    claim ──(not claimed)──> END  (status "skipped")
      │
    extract_pdf ─> build_sections ─> chunk_sections ─> embed_chunks
      ─> embed_tables ─> extract_figures ─> persist ─> mark_completed ─> END

* ``claim`` atomically claims a pending document, so two workers never
  process the same PDF.
* ``extract_pdf`` reads pages, text lines, headings and tables (PyMuPDF).
* ``build_sections`` drops table-body lines and running headers/footers,
  then groups the remaining lines into heading-delimited sections.
* ``chunk_sections`` splits sections into overlapping, provenance-aware
  chunks.
* ``embed_chunks`` / ``embed_tables`` embed through the shared LangChain
  embeddings model. Any failure stops the pipeline: incomplete embeddings
  are never saved.
* ``extract_figures`` detects and embeds figures; it never fails the
  document.
* ``persist`` replaces pages, chunks, tables and figures in one transaction.
* ``mark_completed`` records the final status.

If any node raises, :func:`process_document` marks the document ``failed``
with the error and re-raises it.

Progress is reported through the optional ``progress_callback`` (passed to
the graph as runtime context). A failing callback never affects processing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Callable, TypedDict

import file_storage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from database.content_repository import save_document_content
from database.document_repository import (
    claim_document_for_processing,
    update_document_processing_status,
)
from ingestion.chunking import (
    chunk_sections,
    filter_running_headers_and_footers,
    filter_table_text_lines,
    split_into_sections,
)
from ingestion.embedding import embed_chunks, embed_tables
from ingestion.extraction.pdf_extractor import process_pdf
from ingestion.figures.pipeline import run_figure_stage
from usage_tracking import track_action


# --------------------------------------------------
# State and runtime context
# --------------------------------------------------


class IngestionState(TypedDict, total=False):
    # Input
    document_id: Any
    file_path: Any

    # claim
    claimed: bool

    # extract_pdf
    extracted_data: dict
    pages: list
    text_blocks: list
    text_lines: list
    formatted_spans: list
    headings: list
    tables: list

    # build_sections
    sections: list

    # chunk_sections
    chunks: list

    # embed_chunks / embed_tables
    embedded_chunks: list
    embedded_tables: list

    # extract_figures (None: skipped, keep figures from an earlier run)
    figures: list | None

    # persist
    save_result: dict

    # Final result returned by process_document
    result: dict


@dataclass
class IngestionContext:
    """Per-run settings that are not part of the document state."""

    progress_callback: Callable[[dict], None] | None = None
    # Opens the PDF; in r2 mode it is downloaded once and shared by the nodes.
    files: file_storage.LocalFiles = field(default_factory=file_storage.LocalFiles)

    def report(self, stage, progress, details=None, **extra):
        """Send a progress update; a failing callback is logged and ignored."""
        if self.progress_callback is None:
            return

        payload = {
            "stage": stage,
            "progress_percent": progress,
            "details": details,
            **extra,
        }

        try:
            self.progress_callback(payload)
        except Exception as error:
            print(f"Progress callback failed: {error}")


# --------------------------------------------------
# Nodes
# --------------------------------------------------


def claim(state: IngestionState) -> dict:
    """Atomically claim the document; an unclaimable one is skipped."""
    claimed = claim_document_for_processing(state["document_id"])

    if claimed:
        return {"claimed": True}

    print(
        "Document could not be claimed. "
        "It may already be processing or no longer pending."
    )

    return {
        "claimed": False,
        "result": {
            "document_id": str(state["document_id"]),
            "file_path": str(state["file_path"]),
            "status": "skipped",
            "page_count": 0,
            "chunk_count": 0,
            "table_count": 0,
        },
    }


def extract_pdf(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Extract pages, text blocks/lines, headings and tables from the PDF."""
    runtime.context.report(
        "PDF extraction",
        5,
        "Extracting pages, headings and tables",
    )

    extracted_data = process_pdf(str(runtime.context.files.path(state["file_path"])))

    pages = extracted_data["pages"]
    text_blocks = extracted_data.get("text_blocks", [])
    text_lines = extracted_data.get("text_lines", [])
    formatted_spans = extracted_data.get("formatted_spans", [])
    headings = extracted_data.get("headings", [])
    tables = extracted_data.get("tables", [])

    print(f"Pages extracted: {len(pages)}")
    print(f"Text blocks extracted: {len(text_blocks)}")
    print(f"Text lines extracted: {len(text_lines)}")
    print(f"Formatted spans extracted: {len(formatted_spans)}")
    print(f"Headings detected: {len(headings)}")
    print(f"Tables extracted: {len(tables)}")

    runtime.context.report(
        "PDF extraction",
        10,
        (
            f"Extracted {len(pages)} pages, "
            f"{len(headings)} headings and "
            f"{len(tables)} tables"
        ),
        total_pages=len(pages),
        total_text_blocks=len(text_blocks),
        total_text_lines=len(text_lines),
        total_formatted_spans=len(formatted_spans),
        total_headings=len(headings),
        total_tables=len(tables),
    )

    return {
        "extracted_data": extracted_data,
        "pages": pages,
        "text_blocks": text_blocks,
        "text_lines": text_lines,
        "formatted_spans": formatted_spans,
        "headings": headings,
        "tables": tables,
    }


def build_sections(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """
    Group paragraph lines into heading-delimited sections.

    Table-body lines and repeated running headers/footers are excluded from
    a copy of the lines. The original extracted text_lines stay untouched:
    they are persisted with the pages and remain the canonical extraction
    data, and section source offsets still refer to the canonical page text.
    """
    pages = state["pages"]

    paragraph_text_lines, excluded_table_line_count = filter_table_text_lines(
        text_lines=state["text_lines"],
        tables=state["tables"],
    )
    paragraph_text_lines = filter_running_headers_and_footers(
        paragraph_text_lines,
        pages=pages,
    )

    print(
        f"Paragraph lines retained: {len(paragraph_text_lines)}; "
        f"table-overlapping lines excluded: {excluded_table_line_count}"
    )

    sections = split_into_sections(
        pages=pages,
        headings=state["headings"],
        text_lines=paragraph_text_lines,
    )

    print(f"Sections generated: {len(sections)}")

    runtime.context.report(
        "Section generation",
        20,
        (
            f"Generated {len(sections)} sections from "
            f"{len(paragraph_text_lines)} paragraph lines; "
            f"excluded {excluded_table_line_count} table-overlapping lines"
        ),
        paragraph_line_count=len(paragraph_text_lines),
        excluded_table_line_count=excluded_table_line_count,
    )

    return {"sections": sections}


def chunk_document(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Split sections into overlapping chunks with exact source spans."""
    chunks = chunk_sections(state["sections"])

    print(f"Chunks generated: {len(chunks)}")

    # Chunk text is never modified after source offsets are calculated.
    runtime.context.report(
        "Chunk generation",
        30,
        f"Generated {len(chunks)} chunks",
        total_chunks=len(chunks),
    )

    return {"chunks": chunks}


def embed_document_chunks(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Embed every chunk; any failure stops the pipeline (nothing is saved)."""
    chunks = state["chunks"]

    def embedding_progress(progress):
        completed = progress["completed_chunks"]
        total = progress["total_chunks"]

        embedding_percentage = completed / total * 100 if total else 100

        # Text embedding stage occupies 30% to 65%.
        overall_percentage = 30 + (embedding_percentage * 0.35)

        runtime.context.report(
            "Embedding generation",
            round(overall_percentage, 2),
            f"Generated embeddings for {completed}/{total} chunks",
            completed_chunks=completed,
            total_chunks=total,
            successful_chunks=progress["successful_chunks"],
            failed_chunks=progress["failed_chunks"],
            current_batch=progress["current_batch"],
            total_batches=progress["total_batches"],
        )

    embedding_result = embed_chunks(
        chunks=chunks,
        progress_callback=embedding_progress,
    )

    successful_embeddings = embedding_result["results"]
    failures = embedding_result["failures"]

    print(f"Successful chunk embeddings: {len(successful_embeddings)}")
    print(f"Failed chunk embeddings: {len(failures)}")

    # Do not save incomplete chunk embeddings.
    if failures or len(successful_embeddings) != len(chunks):
        reason = failures[0]["error"] if failures else "missing results"
        raise RuntimeError(
            f"Chunk embedding generation incomplete: "
            f"{len(failures)} chunk failures. {reason}"
        )

    return {"embedded_chunks": successful_embeddings}


def embed_document_tables(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Embed every table; any failure stops the pipeline (nothing is saved)."""
    tables = state["tables"]

    def table_embedding_progress(progress):
        completed = progress["completed_chunks"]
        total = progress["total_chunks"]

        embedding_percentage = completed / total * 100 if total else 100

        # Table embedding stage occupies 65% to 85%.
        overall_percentage = 65 + (embedding_percentage * 0.20)

        runtime.context.report(
            "Table embedding generation",
            round(overall_percentage, 2),
            f"Generated table embeddings for {completed}/{total} tables",
            completed_tables=completed,
            total_tables=total,
            successful_tables=progress["successful_chunks"],
            failed_tables=progress["failed_chunks"],
            current_batch=progress["current_batch"],
            total_batches=progress["total_batches"],
        )

    table_embedding_result = embed_tables(
        tables=tables,
        progress_callback=table_embedding_progress,
    )

    embedded_tables = table_embedding_result["results"]
    table_failures = table_embedding_result["failures"]

    print(f"Successful table embeddings: {len(embedded_tables)}")
    print(f"Failed table embeddings: {len(table_failures)}")

    # Do not save if any table embedding failed.
    if table_failures or len(embedded_tables) != len(tables):
        reason = (
            table_failures[0]["error"] if table_failures else "missing results"
        )
        raise RuntimeError(
            f"Table embedding generation incomplete: "
            f"{len(table_failures)} table failures. {reason}"
        )

    return {"embedded_tables": embedded_tables}


def extract_figures(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """
    Detect and embed figures (charts, diagrams, images).

    This stage never fails the document: on error it returns None and any
    figures stored by an earlier run are kept.
    """
    runtime.context.report(
        "Figure extraction",
        86,
        "Detecting figures and captions",
    )

    figures = run_figure_stage(
        document_id=state["document_id"],
        file_path=str(runtime.context.files.path(state["file_path"])),
        tables=state["tables"],
    )

    if figures is None:
        print("Figures: skipped (disabled or extraction failed)")
    else:
        print(f"Figures extracted: {len(figures)}")

    return {"figures": figures}


def persist(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Replace pages, chunks, tables and figures in one transaction."""
    pages = state["pages"]
    embedded_chunks = state["embedded_chunks"]
    embedded_tables = state["embedded_tables"]

    runtime.context.report(
        "Database storage",
        90,
        (
            f"Saving {len(pages)} pages, "
            f"{len(embedded_chunks)} chunks and "
            f"{len(embedded_tables)} tables"
        ),
    )

    save_result = save_document_content(
        document_id=state["document_id"],
        pages=pages,
        chunks=embedded_chunks,
        tables=embedded_tables,
        text_blocks=state["text_blocks"],
        text_lines=state["text_lines"],
        formatted_spans=state["formatted_spans"],
        headings=state["headings"],
        figures=state["figures"],
    )

    saved_page_count = save_result["page_count"]
    saved_chunk_count = save_result["chunk_count"]
    saved_table_count = save_result["table_count"]
    saved_figure_count = save_result.get("figure_count")

    print(f"Pages saved: {saved_page_count}")
    print(f"Chunks saved: {saved_chunk_count}")
    print(f"Tables saved: {saved_table_count}")
    print(
        "Figures saved: "
        f"{saved_figure_count if saved_figure_count is not None else 'unchanged'}"
    )

    runtime.context.report(
        "Database storage",
        95,
        (
            f"Saved {saved_page_count} pages, "
            f"{saved_chunk_count} chunks and "
            f"{saved_table_count} tables"
        ),
        page_count=saved_page_count,
        chunk_count=saved_chunk_count,
        table_count=saved_table_count,
    )

    return {"save_result": save_result}


def mark_completed(
    state: IngestionState,
    runtime: Runtime[IngestionContext],
) -> dict:
    """Mark the document completed and build the pipeline result."""
    save_result = state["save_result"]
    saved_page_count = save_result["page_count"]
    saved_chunk_count = save_result["chunk_count"]
    saved_table_count = save_result["table_count"]

    update_document_processing_status(
        document_id=state["document_id"],
        status="completed",
        chunk_count=saved_chunk_count,
        processed_at=datetime.now(timezone.utc),
        processing_error=None,
    )

    runtime.context.report(
        "Completed",
        100,
        (
            f"Successfully processed {saved_page_count} pages, "
            f"{saved_chunk_count} chunks and "
            f"{saved_table_count} tables"
        ),
        page_count=saved_page_count,
        chunk_count=saved_chunk_count,
        table_count=saved_table_count,
    )

    print("Document processing completed successfully.")

    return {
        "result": {
            "document_id": str(state["document_id"]),
            "file_path": str(state["file_path"]),
            "status": "completed",
            "page_count": saved_page_count,
            "chunk_count": saved_chunk_count,
            "table_count": saved_table_count,
            "figure_count": save_result.get("figure_count"),
            "sections_count": len(state["sections"]),
            "extracted_data": state["extracted_data"],
            "sections": state["sections"],
            "chunks": state["embedded_chunks"],
            "tables": state["embedded_tables"],
        }
    }


# --------------------------------------------------
# Graph
# --------------------------------------------------


def _route_after_claim(state: IngestionState) -> str:
    return "extract_pdf" if state.get("claimed") else END


def build_ingestion_graph():
    """Build and compile the ingestion StateGraph."""
    graph = StateGraph(IngestionState, context_schema=IngestionContext)

    graph.add_node("claim", claim)
    graph.add_node("extract_pdf", extract_pdf)
    graph.add_node("build_sections", build_sections)
    graph.add_node("chunk_sections", chunk_document)
    graph.add_node("embed_chunks", embed_document_chunks)
    graph.add_node("embed_tables", embed_document_tables)
    graph.add_node("extract_figures", extract_figures)
    graph.add_node("persist", persist)
    graph.add_node("mark_completed", mark_completed)

    graph.add_edge(START, "claim")
    graph.add_conditional_edges(
        "claim",
        _route_after_claim,
        ["extract_pdf", END],
    )
    graph.add_edge("extract_pdf", "build_sections")
    graph.add_edge("build_sections", "chunk_sections")
    graph.add_edge("chunk_sections", "embed_chunks")
    graph.add_edge("embed_chunks", "embed_tables")
    graph.add_edge("embed_tables", "extract_figures")
    graph.add_edge("extract_figures", "persist")
    graph.add_edge("persist", "mark_completed")
    graph.add_edge("mark_completed", END)

    return graph.compile(name="document_ingestion")


@lru_cache(maxsize=1)
def get_ingestion_graph():
    """The compiled ingestion graph (built once per process)."""
    return build_ingestion_graph()


# --------------------------------------------------
# Entry point
# --------------------------------------------------


def process_document(document_id, file_path, progress_callback=None):
    """
    Process a single PDF document through the ingestion graph.

    Returns the pipeline result (status "completed" or "skipped"). On any
    error the document is marked "failed" with the error message and the
    error is re-raised.
    """

    print(f"\nProcessing document: {file_path}")

    try:
        with track_action("process_pdf"), file_storage.LocalFiles() as files:
            final_state = get_ingestion_graph().invoke(
                {"document_id": document_id, "file_path": file_path},
                context=IngestionContext(
                    progress_callback=progress_callback,
                    files=files,
                ),
            )
        return final_state["result"]

    except Exception as error:
        print(f"Processing failed: {error}")

        update_document_processing_status(
            document_id=document_id,
            status="failed",
            processed_at=None,
            processing_error=str(error),
        )

        raise
