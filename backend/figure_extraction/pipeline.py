"""
Figure stage of document processing.

run_figure_stage() detects figures, builds their search text, embeds it,
writes the PNGs, and returns records ready for save_document_content(). It
never raises: a failure is logged and None is returned, so the document is
still processed (and figures stored by an earlier run are kept).
"""

from __future__ import annotations

from figure_extraction import config
from figure_extraction.captions import guess_figure_type
from figure_extraction.detector import detect_figures
from figure_extraction.storage import (
    delete_document_figures,
    figure_filename,
    write_figure,
)

DETECTION_METHOD = "pymupdf"
TYPE_METHOD = "caption_keywords"

TYPE_LABELS = {
    "bar_chart": "bar chart",
    "line_chart": "line chart",
    "pie_chart": "pie chart",
    "scatter_plot": "scatter plot",
    "diagram_flowchart": "diagram / flowchart",
    "architecture": "architecture diagram",
    "equation": "equation",
    "photo_or_medical_image": "image",
    "other": "figure",
}


def _linearize_data(data_json, max_rows=12):
    """Chart data as text, labelled approximate (values are estimates)."""
    if not isinstance(data_json, dict):
        return ""
    columns = data_json.get("columns") or []
    rows = data_json.get("rows") or []
    if not rows:
        return ""
    lines = ["Data (approximate, estimated from chart):"]
    if columns:
        lines.append(" | ".join(str(column) for column in columns))
    for row in rows[:max_rows]:
        if isinstance(row, (list, tuple)):
            lines.append(" | ".join("" if value is None else str(value) for value in row))
    return "\n".join(lines)


def build_search_text(figure):
    """
    Text that makes a figure findable: label, caption, citing sentences,
    description and (approximate) data. None when there is nothing to search
    on, e.g. an uncaptioned image that is never cited.
    """
    caption = (figure.get("caption") or "").strip()
    references = figure.get("referenced_by") or []
    if isinstance(references, str):
        references = [line for line in references.splitlines() if line.strip()]
    description = (figure.get("description") or "").strip()
    data_text = _linearize_data(figure.get("data_json"))

    if not (caption or references or description or data_text):
        return None

    number = figure.get("figure_number")
    type_label = TYPE_LABELS.get(figure.get("figure_type") or "other", "figure")
    heading = f"Figure {number}" if number else "Figure"
    parts = [f"{heading} ({type_label}), page {figure.get('page_number')}."]
    if caption:
        parts.append(f"Caption: {caption}")
    if references:
        parts.append("Referenced in text: " + " ".join(references))
    if description:
        parts.append(f"Description: {description}")
    if data_text:
        parts.append(data_text)
    return "\n".join(parts)


def _embed(records):
    """Attach embeddings to records with search text; failures leave None."""
    from embeddings.batch_processor import generate_embeddings_in_batches

    inputs = [
        {
            "chunk_index": record["figure_index"],
            "content": record["search_text"],
            "section_title": (
                f"Figure {record['figure_number']}"
                if record.get("figure_number") else "Figure"
            ),
        }
        for record in records
        if record.get("search_text")
    ]
    if not inputs:
        return 0

    result = generate_embeddings_in_batches(chunks=inputs)
    vectors = {item["chunk_index"]: item["embedding"] for item in result["results"]}
    for record in records:
        record["embedding"] = vectors.get(record["figure_index"])

    for failure in result["failures"]:
        print(
            f"[FIGURES] Embedding failed for figure {failure['chunk_index']}: "
            f"{failure['error']}"
        )
    return len(vectors)


def build_figure_records(document_id, detected):
    """Turn detector output into storage records (no I/O)."""
    records = []
    for figure_index, figure in enumerate(detected, start=1):
        figure_type, confidence = guess_figure_type(figure.get("caption"))
        record = {
            "figure_index": figure_index,
            "figure_number": figure.get("figure_number"),
            "page_number": figure["page_number"],
            "bbox": figure.get("bbox"),
            "image_path": figure_filename(document_id, figure["page_number"], figure_index),
            "image_width": figure.get("image_width"),
            "image_height": figure.get("image_height"),
            "image_hash": figure.get("image_hash"),
            "figure_type": figure_type,
            "caption": figure.get("caption"),
            "referenced_by": "\n".join(figure.get("referenced_by") or []) or None,
            "description": None,
            "data_json": None,
            "latex": None,
            "method": f"{DETECTION_METHOD}+{TYPE_METHOD}" if confidence else DETECTION_METHOD,
            "confidence": confidence,
            "status": "extracted",
            "error": None,
            "embedding": None,
            "png": figure.get("png"),
        }
        record["search_text"] = build_search_text({
            **record,
            "referenced_by": figure.get("referenced_by") or [],
        })
        records.append(record)
    return records


def run_figure_stage(document_id, file_path, tables=None, embed=None):
    """
    Detect, describe (caption-level), embed and store figures for a document.

    Returns the list of figure records for save_document_content(figures=...),
    [] when the PDF has none, or None when extraction is disabled or failed
    (callers then leave previously stored figures untouched).
    """
    if not config.FIGURE_EXTRACTION_ENABLED:
        return None

    if embed is None:
        embed = config.FIGURE_EMBEDDINGS_ENABLED

    try:
        detected = detect_figures(file_path, tables=tables, render=True)
        records = build_figure_records(document_id, detected)
    except Exception as error:
        print(f"[FIGURES] Extraction failed for {file_path}: {type(error).__name__}: {error}")
        return None

    if embed and records:
        try:
            embedded = _embed(records)
            print(f"[FIGURES] Embedded {embedded}/{sum(1 for r in records if r['search_text'])} figures")
        except Exception as error:
            # Figures are still stored and listed; they are found lexically
            # until a later run embeds them.
            print(f"[FIGURES] Embedding failed: {type(error).__name__}: {error}")

    # Files are replaced only after detection succeeded.
    delete_document_figures(document_id)
    for record in records:
        png = record.pop("png", None)
        if not png:
            record["status"] = "failed"
            record["error"] = "No image rendered."
            record["image_path"] = None
            continue
        try:
            write_figure(record["image_path"], png)
        except OSError as error:
            print(f"[FIGURES] Could not write {record['image_path']}: {error}")
            record["status"] = "failed"
            record["error"] = f"Image could not be saved: {error}"
            record["image_path"] = None

    return records
