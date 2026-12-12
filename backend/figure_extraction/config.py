"""Figure extraction settings, read from backend/.env (see .env.example)."""

import os
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _env_bool(name, default):
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in ("0", "false", "no", "off", "disabled")


def _env_int(name, default, minimum=None):
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError):
        value = default
    if minimum is not None:
        value = max(minimum, value)
    return value


def _env_float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


# Master switch: when off, document processing skips figures entirely and
# keeps any figures already stored.
FIGURE_EXTRACTION_ENABLED = _env_bool("FIGURE_EXTRACTION_ENABLED", True)

# Where cropped PNGs are written. Relative paths are resolved from backend/.
_storage = Path(os.getenv("FIGURE_STORAGE_DIR", "figures"))
FIGURE_STORAGE_DIR = _storage if _storage.is_absolute() else BACKEND_DIR / _storage

# Render resolution for crops.
FIGURE_RENDER_DPI = _env_int("FIGURE_RENDER_DPI", 200, minimum=72)

# Smallest rendered width AND height (pixels at FIGURE_RENDER_DPI) kept as a
# figure. Smaller images are icons, bullets or decorations.
FIGURE_MIN_SIZE_PX = _env_int("FIGURE_MIN_SIZE_PX", 150, minimum=16)

# Images without a caption are kept only when they cover at least this share
# of the page (logos and author photos are smaller).
FIGURE_UNCAPTIONED_MIN_PAGE_SHARE = _env_float("FIGURE_UNCAPTIONED_MIN_PAGE_SHARE", 0.06)

# Safety cap per document (very image-heavy PDFs such as scans).
FIGURE_MAX_PER_DOCUMENT = _env_int("FIGURE_MAX_PER_DOCUMENT", 60, minimum=1)

# Embed figure search text so figures are found semantically.
FIGURE_EMBEDDINGS_ENABLED = _env_bool("FIGURE_EMBEDDINGS_ENABLED", True)

# Search: include figures in results, and how many per paper.
FIGURE_SEARCH_ENABLED = _env_bool("FIGURE_SEARCH_ENABLED", True)
FIGURES_PER_DOCUMENT = _env_int("FIGURES_PER_DOCUMENT", 2, minimum=1)
