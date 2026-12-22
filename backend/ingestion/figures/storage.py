"""Figure PNG files under FIGURE_STORAGE_DIR, named <doc_id>_p<page>_fig<n>.png."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ingestion.figures import config

_SAFE_NAME = re.compile(r"^[0-9a-fA-F-]{36}_p\d+_fig\d+\.png$")


def figure_filename(document_id, page_number, figure_index):
    return f"{document_id}_p{int(page_number)}_fig{int(figure_index)}.png"


def storage_dir(create=False):
    directory = Path(config.FIGURE_STORAGE_DIR)
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_figure(filename, png_bytes):
    """Write atomically (temp file + rename) and return the file name."""
    directory = storage_dir(create=True)
    target = directory / filename
    temporary = target.with_suffix(".png.tmp")
    temporary.write_bytes(png_bytes)
    os.replace(temporary, target)
    return filename


def delete_document_figures(document_id):
    """Remove every stored PNG of a document; returns how many were removed."""
    directory = storage_dir()
    if not directory.exists():
        return 0
    removed = 0
    for path in directory.glob(f"{document_id}_p*_fig*.png"):
        try:
            path.unlink()
            removed += 1
        except OSError as error:
            print(f"[FIGURES] Could not remove {path.name}: {error}")
    return removed


def resolve_figure_path(filename):
    """
    Absolute path of a stored figure, or None when the name is not a figure
    file name or the file is missing. Rejects anything that could leave the
    storage directory.
    """
    if not filename or not _SAFE_NAME.match(str(filename)):
        return None
    directory = storage_dir().resolve()
    path = (directory / filename).resolve()
    if path.parent != directory or not path.is_file():
        return None
    return path
