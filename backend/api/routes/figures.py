from uuid import UUID

import file_storage
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from database.figure_repository import get_figure, list_document_figures
from ingestion.figures.storage import read_remote_figure, resolve_figure_path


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

    # Reprocessing creates new figure ids, so the image behind one id never
    # changes.
    headers = {"Cache-Control": "public, max-age=86400, immutable"}
    not_available = HTTPException(status_code=404, detail="Figure image not available.")

    if file_storage.is_remote():
        # The bucket is private: images are passed on by the backend.
        try:
            content = read_remote_figure(figure.get("image_path"))
        except file_storage.StorageError as error:
            print(f"[FIGURES] {error}")
            raise HTTPException(
                status_code=503, detail="Figure image is temporarily unavailable."
            ) from error
        if content is None:
            raise not_available
        return Response(content, media_type="image/png", headers=headers)

    path = resolve_figure_path(figure.get("image_path"))
    if path is None:
        raise not_available

    return FileResponse(path, media_type="image/png", headers=headers)
