"""
PyMuPDF figure detection: find figure regions, attach captions, crop PNGs.

Regions come from two sources on each page:
* embedded raster images (page.get_image_info), and
* vector drawings clustered into blocks (page.cluster_drawings), which is
  how most charts and diagrams in born-digital papers are drawn.

Nearby regions are merged, then each merged region is matched to the
nearest "Figure N" / "Fig. N" / "Chart N" / "Diagram N" caption directly
below (or above) it in the same column. Regions sharing a caption (sub-
figures a, b, ...) become one figure. Vector regions without a caption are
dropped (they are usually table rules, boxes and decorations); raster images
without a caption are kept only when large and not repeated across pages
(repeated images are logos).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import pymupdf

from figure_extraction import config
from figure_extraction.captions import find_reference_sentences, parse_caption


# Captions sit within this distance (PDF points) below / above the figure.
MAX_CAPTION_GAP_BELOW = 90.0
MAX_CAPTION_GAP_ABOVE = 60.0
# Regions closer than this are parts of one figure.
MERGE_GAP = 10.0
# Axis labels and legends within this margin are pulled into the crop.
LABEL_MARGIN = 14.0
CROP_PADDING = 4.0
# Top / bottom page bands where running headers, footers and logos live.
PAGE_BAND_SHARE = 0.07
MAX_ASPECT_RATIO = 10.0
# Table overlap above which a vector region is treated as a table.
TABLE_OVERLAP_SHARE = 0.5


@dataclass
class Region:
    rect: pymupdf.Rect
    kind: str  # "image" | "drawing"
    xrefs: set = field(default_factory=set)


def _rect_from_coordinates(coordinates):
    if not isinstance(coordinates, dict):
        return None
    try:
        rect = pymupdf.Rect(
            float(coordinates["x0"]), float(coordinates["y0"]),
            float(coordinates["x1"]), float(coordinates["y1"]),
        )
    except (KeyError, TypeError, ValueError):
        return None
    return None if rect.is_empty or rect.is_infinite else rect


def table_rects_by_page(tables):
    """{page_number: [Rect, ...]} from extracted or stored table coordinates."""
    by_page = {}
    for table in tables or []:
        page_number = table.get("page_number") or table.get("page_start")
        rect = _rect_from_coordinates(table.get("coordinates"))
        if page_number and rect is not None:
            by_page.setdefault(int(page_number), []).append(rect)
    return by_page


def _area(rect):
    return max(0.0, rect.width) * max(0.0, rect.height)


def _overlap_share(rect, other):
    """Share of rect's area that lies inside other."""
    area = _area(rect)
    return _area(rect & other) / area if area else 0.0


def _gap(a, b):
    """Shortest distance between two rectangles (0 when they touch)."""
    dx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
    dy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
    return max(dx, dy)


def _horizontal_overlap(a, b):
    overlap = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    narrower = min(a.width, b.width)
    return overlap / narrower if narrower > 0 else 0.0


def _merge_regions(regions):
    """Union regions that overlap or nearly touch, until stable."""
    merged = [Region(pymupdf.Rect(r.rect), r.kind, set(r.xrefs)) for r in regions]
    changed = True
    while changed:
        changed = False
        result = []
        while merged:
            current = merged.pop()
            index = 0
            while index < len(merged):
                if _gap(current.rect, merged[index].rect) <= MERGE_GAP:
                    other = merged.pop(index)
                    current.rect |= other.rect
                    current.xrefs |= other.xrefs
                    if other.kind != current.kind:
                        current.kind = "mixed"
                    changed = True
                else:
                    index += 1
            result.append(current)
        merged = result
    return merged


def _text_blocks(page):
    """[(Rect, text)] for text blocks on the page."""
    blocks = []
    for block in page.get_text("blocks"):
        x0, y0, x1, y1, text, _number, block_type = block[:7]
        if block_type != 0 or not str(text).strip():
            continue
        blocks.append((pymupdf.Rect(x0, y0, x1, y1), str(text)))
    return blocks


def _text_lines(page):
    """[(Rect, text)] for individual text lines (used for axis labels)."""
    lines = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            if text.strip():
                lines.append((pymupdf.Rect(line["bbox"]), text.strip()))
    return lines


def _page_regions(page, min_side_pt, table_rects):
    page_rect = page.rect
    page_area = _area(page_rect)
    regions = []

    for info in page.get_image_info(xrefs=True):
        rect = pymupdf.Rect(info["bbox"]) & page_rect
        if rect.is_empty:
            continue
        # Full-page images are scans or backgrounds, not figures.
        if page_area and _area(rect) / page_area > 0.85:
            continue
        regions.append(Region(rect, "image", {info.get("xref") or 0}))

    try:
        clusters = page.cluster_drawings()
    except Exception as error:  # older PyMuPDF or malformed drawings
        print(f"[FIGURES] Drawing clustering failed on page {page.number + 1}: {error}")
        clusters = []

    for cluster in clusters:
        rect = pymupdf.Rect(cluster) & page_rect
        if rect.is_empty:
            continue
        # Thin rules (table lines, separators) and tiny marks are not figures.
        if min(rect.width, rect.height) < min_side_pt * 0.5:
            continue
        if any(_overlap_share(rect, table) >= TABLE_OVERLAP_SHARE for table in table_rects):
            continue
        regions.append(Region(rect, "drawing"))

    return regions


def _match_caption(rect, captions):
    """Index of the caption that best fits rect, or None."""
    best, best_score = None, None
    for index, caption in enumerate(captions):
        cap_rect = caption["rect"]
        if _horizontal_overlap(rect, cap_rect) < 0.3:
            continue
        below = cap_rect.y0 - rect.y1
        above = rect.y0 - cap_rect.y1
        if -10.0 <= below <= MAX_CAPTION_GAP_BELOW:
            score = max(below, 0.0)
        elif -10.0 <= above <= MAX_CAPTION_GAP_ABOVE:
            # Captions above figures are less common in papers.
            score = max(above, 0.0) + 15.0
        else:
            continue
        if best_score is None or score < best_score:
            best, best_score = index, score
    return best


def _trim_captions(region, captions):
    """
    Some figures carry a background box that also covers their caption, so
    the caption lies inside the drawing cluster. Cut the region at such a
    caption: above it when the caption is in the lower half, else below it.
    """
    rect = pymupdf.Rect(region.rect)
    for caption in captions:
        cap = caption["rect"]
        if _overlap_share(cap, rect) < 0.5:
            continue
        if (cap.y0 + cap.y1) / 2 >= (rect.y0 + rect.y1) / 2:
            rect.y1 = min(rect.y1, cap.y0 - CROP_PADDING - 2.0)
        else:
            rect.y0 = max(rect.y0, cap.y1 + CROP_PADDING + 2.0)
    region.rect = rect
    return region


def _absorb_labels(rect, lines, caption_rects, page_rect, band):
    """Grow rect to include short text lines (axis labels, legends) around it."""
    grown = pymupdf.Rect(rect)
    search = pymupdf.Rect(rect.x0 - LABEL_MARGIN, rect.y0 - LABEL_MARGIN,
                          rect.x1 + LABEL_MARGIN, rect.y1 + LABEL_MARGIN)
    for line_rect, text in lines:
        if any(_overlap_share(line_rect, cap) > 0.5 for cap in caption_rects):
            continue
        if len(text) > 60:
            continue
        # Running headers / page numbers are never part of a figure.
        if line_rect.y1 <= page_rect.y0 + band or line_rect.y0 >= page_rect.y1 - band:
            continue
        if _overlap_share(line_rect, search) >= 0.6:
            grown |= line_rect
    return grown


def _image_xrefs_by_page(document):
    counts = {}
    for page in document:
        for xref in {info.get("xref") for info in page.get_image_info(xrefs=True)}:
            if xref:
                counts[xref] = counts.get(xref, 0) + 1
    return counts


def detect_figures(pdf_path, tables=None, render=True):
    """
    Detect figures in a PDF.

    Returns a list of dicts in reading order:
        page_number, bbox, caption, figure_number, referenced_by (list),
        png (bytes, when render=True), image_width, image_height, image_hash,
        source ("image" | "drawing" | "mixed").

    Errors on one page are logged and that page is skipped.
    """
    min_side_pt = config.FIGURE_MIN_SIZE_PX * 72.0 / config.FIGURE_RENDER_DPI
    tables_by_page = table_rects_by_page(tables)
    figures = []

    with pymupdf.open(pdf_path) as document:
        page_texts = [page.get_text("text") for page in document]
        xref_counts = _image_xrefs_by_page(document)

        for page in document:
            page_number = page.number + 1
            try:
                figures.extend(
                    _detect_on_page(
                        page,
                        page_number,
                        min_side_pt,
                        tables_by_page.get(page_number, []),
                        xref_counts,
                        render,
                    )
                )
            except Exception as error:
                print(f"[FIGURES] Page {page_number} skipped: {type(error).__name__}: {error}")

            if len(figures) >= config.FIGURE_MAX_PER_DOCUMENT:
                print(f"[FIGURES] Stopped at FIGURE_MAX_PER_DOCUMENT={config.FIGURE_MAX_PER_DOCUMENT}")
                figures = figures[: config.FIGURE_MAX_PER_DOCUMENT]
                break

    for figure in figures:
        figure["referenced_by"] = find_reference_sentences(
            page_texts,
            figure.get("figure_number"),
            figure.get("caption"),
        )

    return figures


def _detect_on_page(page, page_number, min_side_pt, table_rects, xref_counts, render):
    page_rect = page.rect
    page_area = _area(page_rect)
    band = page_rect.height * PAGE_BAND_SHARE

    captions = []
    for rect, text in _text_blocks(page):
        parsed = parse_caption(text)
        if parsed:
            captions.append({"rect": rect, **parsed})

    regions = _merge_regions(_page_regions(page, min_side_pt, table_rects))
    regions = [
        region for region in (_trim_captions(region, captions) for region in regions)
        if not region.rect.is_empty and region.rect.height > 0
    ]
    if not regions:
        return []

    groups = {}  # caption index -> [Region]
    uncaptioned = []
    for region in regions:
        caption_index = _match_caption(region.rect, captions)
        if caption_index is None:
            uncaptioned.append(region)
        else:
            groups.setdefault(caption_index, []).append(region)

    candidates = []
    for caption_index, members in groups.items():
        rect = pymupdf.Rect(members[0].rect)
        kinds = {member.kind for member in members}
        for member in members[1:]:
            rect |= member.rect
        candidates.append((rect, captions[caption_index], "mixed" if len(kinds) > 1 else kinds.pop()))

    for region in uncaptioned:
        if region.kind == "drawing":
            continue
        rect = region.rect
        if page_area and _area(rect) / page_area < config.FIGURE_UNCAPTIONED_MIN_PAGE_SHARE:
            continue
        if rect.y1 <= page_rect.y0 + band or rect.y0 >= page_rect.y1 - band:
            continue
        # The same image on several pages is a logo or decoration.
        if any(xref_counts.get(xref, 0) > 1 for xref in region.xrefs if xref):
            continue
        candidates.append((rect, None, region.kind))

    caption_rects = [caption["rect"] for caption in captions]
    lines = _text_lines(page) if candidates else []
    results = []

    for rect, caption, kind in candidates:
        if max(rect.width, rect.height) / max(1.0, min(rect.width, rect.height)) > MAX_ASPECT_RATIO:
            continue
        if kind != "image":
            rect = _absorb_labels(rect, lines, caption_rects, page_rect, band)
        rect = pymupdf.Rect(
            rect.x0 - CROP_PADDING, rect.y0 - CROP_PADDING,
            rect.x1 + CROP_PADDING, rect.y1 + CROP_PADDING,
        ) & page_rect
        if rect.width < min_side_pt or rect.height < min_side_pt:
            continue

        figure = {
            "page_number": page_number,
            "bbox": {
                "x0": round(rect.x0, 2), "y0": round(rect.y0, 2),
                "x1": round(rect.x1, 2), "y1": round(rect.y1, 2),
            },
            "caption": caption["text"] if caption else None,
            "figure_number": caption["number"] if caption else None,
            "source": kind,
        }

        if render:
            pixmap = page.get_pixmap(clip=rect, dpi=config.FIGURE_RENDER_DPI, alpha=False)
            if pixmap.width < config.FIGURE_MIN_SIZE_PX or pixmap.height < config.FIGURE_MIN_SIZE_PX:
                continue
            png = pixmap.tobytes("png")
            figure.update({
                "png": png,
                "image_width": pixmap.width,
                "image_height": pixmap.height,
                "image_hash": hashlib.sha256(png).hexdigest(),
            })

        results.append(figure)

    results.sort(key=lambda item: (item["bbox"]["y0"], item["bbox"]["x0"]))
    return results
