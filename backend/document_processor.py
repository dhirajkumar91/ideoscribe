from datetime import datetime, timezone
import math

from pdf_processing.pdf_extractor import process_pdf

from chunking.text_chunker import (
    chunk_sections,
    filter_running_headers_and_footers,
    split_into_sections,
)

from embeddings.batch_processor import (
    generate_embeddings_in_batches,
    generate_table_embeddings_in_batches,
)

from database.content_repository import save_document_content

from figure_extraction.pipeline import run_figure_stage

from database.document_repository import (
    update_document_processing_status,
    claim_document_for_processing,
)



def _valid_bbox(coordinates):
    """Return a normalized PDF bounding box, or None when it is unavailable."""
    if not isinstance(coordinates, dict):
        return None

    try:
        x0 = float(coordinates["x0"])
        y0 = float(coordinates["y0"])
        x1 = float(coordinates["x1"])
        y1 = float(coordinates["y1"])
    except (KeyError, TypeError, ValueError):
        return None

    if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
        return None

    if x1 <= x0 or y1 <= y0:
        return None

    return x0, y0, x1, y1


def _filter_table_text_lines(text_lines, tables, minimum_overlap=0.5):
    """
    Return paragraph lines after excluding lines substantially inside tables.

    The original text_lines collection and its records are never modified.
    A line is excluded only when:
    - it belongs to the same page as an extracted table;
    - its center lies inside the table bounding box; and
    - at least minimum_overlap of its own bounding-box area intersects
      the table.

    Lines without usable geometry are retained to avoid losing source text.
    """
    if not text_lines or not tables:
        return list(text_lines or []), 0

    tables_by_page = {}

    for table in tables:
        page_number = table.get("page_number", table.get("page_start"))
        table_bbox = _valid_bbox(table.get("coordinates"))

        if page_number is None or table_bbox is None:
            continue

        tables_by_page.setdefault(page_number, []).append(table_bbox)

    paragraph_lines = []
    excluded_count = 0

    for line in text_lines:
        line_bbox = _valid_bbox(line.get("coordinates"))
        page_number = line.get("page_number")

        if line_bbox is None or page_number not in tables_by_page:
            paragraph_lines.append(line)
            continue

        lx0, ly0, lx1, ly1 = line_bbox
        line_area = (lx1 - lx0) * (ly1 - ly0)
        line_center_x = (lx0 + lx1) / 2
        line_center_y = (ly0 + ly1) / 2

        overlaps_table = False

        for tx0, ty0, tx1, ty1 in tables_by_page[page_number]:
            intersection_width = max(0.0, min(lx1, tx1) - max(lx0, tx0))
            intersection_height = max(0.0, min(ly1, ty1) - max(ly0, ty0))
            intersection_area = intersection_width * intersection_height

            overlap_ratio = intersection_area / line_area

            center_inside_table = (
                tx0 <= line_center_x <= tx1
                and ty0 <= line_center_y <= ty1
            )

            if center_inside_table and overlap_ratio >= minimum_overlap:
                overlaps_table = True
                break

        if overlaps_table:
            excluded_count += 1
        else:
            paragraph_lines.append(line)

    return paragraph_lines, excluded_count


def process_document(document_id, file_path, progress_callback=None):
    """
    Process a single PDF document.

    Pipeline:
    1. Claim document.
    2. Extract PDF information, including pages and tables.
    3. Split text into sections.
    4. Generate text chunks.
    5. Generate text chunk embeddings.
    6. Generate table embeddings.
    6b. Extract figures (never fails the document).
    7. Save original pages, chunks, tables and figures in one transaction.
    8. Mark document as completed.

    Progress reporting is optional and does not affect
    processing if the callback fails.
    """

    print(f"\nProcessing document: {file_path}")

    def report_progress(stage, progress, details=None, **extra):
        if progress_callback is None:
            return

        payload = {
            "stage": stage,
            "progress_percent": progress,
            "details": details,
            **extra,
        }

        try:
            progress_callback(payload)
        except Exception as error:
            print(f"Progress callback failed: {error}")

    try:
        # Step 1: Atomically claim the document.
        claimed = claim_document_for_processing(document_id)

        if not claimed:
            print(
                "Document could not be claimed. "
                "It may already be processing or no longer pending."
            )

            return {
                "document_id": str(document_id),
                "file_path": str(file_path),
                "status": "skipped",
                "page_count": 0,
                "chunk_count": 0,
                "table_count": 0,
            }

        report_progress(
            "PDF extraction",
            5,
            "Extracting pages, headings and tables",
        )

        # Step 2: Extract PDF content.
        extracted_data = process_pdf(file_path)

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

        report_progress(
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

        # Step 3: Exclude table-body lines and repeated running headers/footers
        # from paragraph sectioning. Keep the original extracted text_lines
        # untouched: they are still persisted with DocumentPage and remain
        # the canonical extraction data.
        paragraph_text_lines, excluded_table_line_count = (
            _filter_table_text_lines(
                text_lines=text_lines,
                tables=tables,
            )
        )
        paragraph_text_lines = filter_running_headers_and_footers(
            paragraph_text_lines,
            pages=pages,
        )

        print(
            f"Paragraph lines retained: {len(paragraph_text_lines)}; "
            f"table-overlapping lines excluded: {excluded_table_line_count}"
        )

        # Only the filtered copy is used to construct paragraph sections.
        # Source offsets still refer to the unchanged canonical page text.
        sections = split_into_sections(
            pages=pages,
            headings=headings,
            text_lines=paragraph_text_lines,
        )

        print(f"Sections generated: {len(sections)}")

        report_progress(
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

        # Step 4: Generate text chunks.
        chunks = chunk_sections(sections)

        print(f"Chunks generated: {len(chunks)}")

        # Do not modify chunk text after source offsets are calculated.
        # The extractor sanitizes canonical page text before creating offsets.

        report_progress(
            "Chunk generation",
            30,
            f"Generated {len(chunks)} chunks",
            total_chunks=len(chunks),
        )

        # Step 5: Generate text chunk embeddings.
        def embedding_progress(progress):
            completed = progress["completed_chunks"]
            total = progress["total_chunks"]

            embedding_percentage = (
                completed / total * 100
                if total
                else 100
            )

            # Text embedding stage occupies 30% to 65%.
            overall_percentage = 30 + (
                embedding_percentage * 0.35
            )

            report_progress(
                "Embedding generation",
                round(overall_percentage, 2),
                (
                    f"Generated embeddings for "
                    f"{completed}/{total} chunks"
                ),
                completed_chunks=completed,
                total_chunks=total,
                successful_chunks=progress["successful_chunks"],
                failed_chunks=progress["failed_chunks"],
                current_batch=progress["current_batch"],
                total_batches=progress["total_batches"],
            )

        embedding_result = generate_embeddings_in_batches(
            chunks=chunks,
            progress_callback=embedding_progress,
        )

        successful_embeddings = embedding_result["results"]
        failures = embedding_result["failures"]

        print(
            f"Successful chunk embeddings: "
            f"{len(successful_embeddings)}"
        )

        print(f"Failed chunk embeddings: {len(failures)}")

        # Do not save incomplete chunk embeddings.
        if failures or len(successful_embeddings) != len(chunks):
            reason = failures[0]["error"] if failures else "missing results"
            raise RuntimeError(
                f"Chunk embedding generation incomplete: "
                f"{len(failures)} chunk failures. {reason}"
            )

        # Step 6: Generate table embeddings.
        def table_embedding_progress(progress):
            completed = progress["completed_chunks"]
            total = progress["total_chunks"]

            embedding_percentage = (
                completed / total * 100
                if total
                else 100
            )

            # Table embedding stage occupies 65% to 85%.
            overall_percentage = 65 + (
                embedding_percentage * 0.20
            )

            report_progress(
                "Table embedding generation",
                round(overall_percentage, 2),
                (
                    f"Generated table embeddings for "
                    f"{completed}/{total} tables"
                ),
                completed_tables=completed,
                total_tables=total,
                successful_tables=progress["successful_chunks"],
                failed_tables=progress["failed_chunks"],
                current_batch=progress["current_batch"],
                total_batches=progress["total_batches"],
            )

        table_embedding_result = generate_table_embeddings_in_batches(
            tables=tables,
            progress_callback=table_embedding_progress,
        )

        embedded_tables = table_embedding_result["results"]
        table_failures = table_embedding_result["failures"]

        print(
            f"Successful table embeddings: "
            f"{len(embedded_tables)}"
        )

        print(f"Failed table embeddings: {len(table_failures)}")

        # Do not save if any table embedding failed.
        if (
            table_failures
            or len(embedded_tables) != len(tables)
        ):
            reason = table_failures[0]["error"] if table_failures else "missing results"
            raise RuntimeError(
                f"Table embedding generation incomplete: "
                f"{len(table_failures)} table failures. {reason}"
            )

        # Step 6b: Figures (charts, diagrams, images). This stage never
        # fails the document: on error it returns None and any figures
        # stored by an earlier run are kept.
        report_progress(
            "Figure extraction",
            86,
            "Detecting figures and captions",
        )

        figures = run_figure_stage(
            document_id=document_id,
            file_path=file_path,
            tables=tables,
        )

        if figures is None:
            print("Figures: skipped (disabled or extraction failed)")
        else:
            print(f"Figures extracted: {len(figures)}")

        # Step 7: Save pages, chunks, tables and figures together.
        # All record types are replaced in one transaction.
        report_progress(
            "Database storage",
            90,
            (
                f"Saving {len(pages)} pages, "
                f"{len(successful_embeddings)} chunks and "
                f"{len(embedded_tables)} tables"
            ),
        )

        save_result = save_document_content(
            document_id=document_id,
            pages=pages,
            chunks=successful_embeddings,
            tables=embedded_tables,
            text_blocks=text_blocks,
            text_lines=text_lines,
            formatted_spans=formatted_spans,
            headings=headings,
            figures=figures,
        )

        saved_page_count = save_result["page_count"]
        saved_chunk_count = save_result["chunk_count"]
        saved_table_count = save_result["table_count"]
        saved_figure_count = save_result.get("figure_count")

        print(f"Pages saved: {saved_page_count}")
        print(f"Chunks saved: {saved_chunk_count}")
        print(f"Tables saved: {saved_table_count}")
        print(f"Figures saved: {saved_figure_count if saved_figure_count is not None else 'unchanged'}")

        report_progress(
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

        # Step 8: Mark document as completed.
        update_document_processing_status(
            document_id=document_id,
            status="completed",
            chunk_count=saved_chunk_count,
            processed_at=datetime.now(timezone.utc),
            processing_error=None,
        )

        report_progress(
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
            "document_id": str(document_id),
            "file_path": str(file_path),
            "status": "completed",
            "page_count": saved_page_count,
            "chunk_count": saved_chunk_count,
            "table_count": saved_table_count,
            "figure_count": saved_figure_count,
            "sections_count": len(sections),
            "extracted_data": extracted_data,
            "sections": sections,
            "chunks": successful_embeddings,
            "tables": embedded_tables,
        }

    except Exception as error:
        print(f"Processing failed: {error}")

        update_document_processing_status(
            document_id=document_id,
            status="failed",
            processed_at=None,
            processing_error=str(error),
        )

        raise
