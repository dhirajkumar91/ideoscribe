"""
Figure PNG files, named <doc_id>_p<page>_fig<n>.png.

Kept by file_storage: under FIGURE_STORAGE_DIR, or in R2.
"""

from __future__ import annotations

import re
from pathlib import Path

import file_storage
from ingestion.figures import config

_SAFE_NAME = re.compile(r"^[0-9a-fA-F-]{36}_p\d+_fig\d+\.png$")


def figure_filename(document_id, page_number, figure_index):
    return f"{document_id}_p{int(page_number)}_fig{int(figure_index)}.png"


def storage_dir():
    return Path(config.FIGURE_STORAGE_DIR)


def write_figure(filename, png_bytes):
    """Save one figure image and return its file name."""
    file_storage.save_bytes(
        file_storage.stored_name(file_storage.FIGURES, filename), png_bytes
    )
    return filename


def delete_document_figures(document_id):
    """Remove every stored PNG of a document; returns how many were removed."""
    try:
        names = file_storage.names_starting_with(
            f"{file_storage.FIGURES}/{document_id}_p"
        )
    except OSError as error:
        print(f"[FIGURES] Could not list old figures: {error}")
        return 0
    removed = 0
    for name in names:
        if not _SAFE_NAME.match(file_storage.file_name(name)):
            continue
        try:
            file_storage.delete(name)
            removed += 1
        except OSError as error:
            print(f"[FIGURES] Could not remove {name}: {error}")
    return removed


def read_remote_figure(filename):
    """
    Bytes of a figure kept in R2, or None when the name is not a figure file
    name or the file is missing.
    """
    if not filename or not _SAFE_NAME.match(str(filename)):
        return None
    try:
        return file_storage.read_bytes(f"{file_storage.FIGURES}/{filename}")
    except FileNotFoundError:
        return None


def resolve_figure_path(filename):
    """
    Absolute path of a figure stored on this computer, or None when the name is not a figure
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
