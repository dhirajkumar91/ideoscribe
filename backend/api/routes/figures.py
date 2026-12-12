from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from database.figure_repository import get_figure, list_document_figures
from figure_extraction.storage import resolve_figure_path


router = APIRouter()

# Fields of a stored figure that are internal (search text is an indexing
# artefact; image_path is a server-local file name).
_PRIVATE_FIELDS = {"search_text", "image_path", "title", "abstract"}


def figure_image_url(figure_id):
    """Path of the figure image, relative to the API base URL."""
    return f"/api/figures/{figure_id}/image"


def serialize_figure(figure):
    """Public figure shape shared by search results and figure endpoints."""
    data = {
        key: value
        for key, value in figure.items()
        if key not in _PRIVATE_FIELDS
    }
    data["image_url"] = figure_image_url(figure["figure_id"])
    # Chart-derived values are estimates read off an image, never reported
    # results; the UI labels them as such.
    data["values_are_estimates"] = bool(figure.get("data_json"))
    return data


@router.get("/document/{document_id}")
def list_figures_for_document(document_id: UUID):
    """
    All figures extracted from one document, in reading order.

    Example:
        GET /api/figures/document/{document_id}
    """
    figures = list_document_figures(document_id)
    return {
        "document_id": str(document_id),
        "total": len(figures),
        "figures": [serialize_figure(figure) for figure in figures],
    }


@router.get("/{figure_id}")
def figure_details(figure_id: UUID):
    """Metadata for one figure (caption, type, description, data)."""
    figure = get_figure(figure_id)
    if figure is None:
        raise HTTPException(status_code=404, detail="Figure not found.")
    return serialize_figure(figure)


@router.get("/{figure_id}/image")
def figure_image(figure_id: UUID):
    """The cropped PNG of one figure."""
    figure = get_figure(figure_id)
    if figure is None:
        raise HTTPException(status_code=404, detail="Figure not found.")

    path = resolve_figure_path(figure.get("image_path"))
    if path is None:
        raise HTTPException(status_code=404, detail="Figure image not available.")

    return FileResponse(
        path,
        media_type="image/png",
        # Reprocessing creates new figure ids, so the image behind one id
        # never changes.
        headers={"Cache-Control": "public, max-age=86400, immutable"},
    )
