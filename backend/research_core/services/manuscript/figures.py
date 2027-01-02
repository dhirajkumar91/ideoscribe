"""Draw manuscript figures as SVG and rasterise them with PyMuPDF (no plotting library needed).

Figure types (the ``figure_type`` of a figure visual):
- ``flow``   — architecture / pipeline diagram: boxes (coloured by role) and arrows, laid out in
               layers from a directed acyclic graph.
- ``gapmap`` — research-gap map: what prior work addresses (with citations) vs what remains open.
- ``gantt``  — work-plan timeline in months, bars coloured by phase.

Everything is deterministic for a given spec, so an export can be re-rendered byte-identically.
Colours follow a fixed categorical order (validated palette); text is always dark ink, so no
information is carried by colour alone (labels and legends name every coloured mark).
"""

from __future__ import annotations

from typing import Any, Callable
from xml.sax.saxutils import escape

CiteFn = Callable[[list[str]], str]

INK = "#1f1f1f"
INK_SOFT = "#555555"
GRID = "#e3e3e3"
FONT = "Helvetica, Arial, sans-serif"

# Categorical slots, fixed order (blue, orange, aqua, yellow, magenta, green, violet, red).
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
ROLE_COLOURS = {  # an entity keeps its hue: roles never repaint when others are absent
    "input": SERIES[0],
    "process": SERIES[2],
    "model": SERIES[6],
    "output": SERIES[1],
    "evaluation": SERIES[5],
}
ROLE_LABELS = {"input": "Data / input", "process": "Processing", "model": "Model", "output": "Output",
               "evaluation": "Evaluation"}


def _tint(hex_colour: str, amount: float = 0.86) -> str:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    mix = [round(c + (255 - c) * amount) for c in (r, g, b)]
    return "#" + "".join(f"{c:02x}" for c in mix)


def _shade(hex_colour: str, amount: float = 0.25) -> str:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(c * (1 - amount)):02x}" for c in (r, g, b))


def text_width(text: str, size: float, bold: bool = False) -> float:
    try:
        import pymupdf  # type: ignore[import-untyped]

        return float(pymupdf.get_text_length(text, fontname="hebo" if bold else "helv", fontsize=size))
    except Exception:  # noqa: BLE001 - characters outside the base font: estimate
        return len(text) * size * (0.6 if bold else 0.55)


def wrap(text: str, max_width: float, size: float, bold: bool = False, max_lines: int = 4) -> list[str]:
    words = (text or "").split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if text_width(trial, size, bold) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,;") + "…"
    return lines or [""]


def _text(x: float, y: float, lines: list[str], size: float, *, anchor: str = "middle", bold: bool = False,
          colour: str = INK, italic: bool = False, line_gap: float = 1.25) -> str:
    weight = ' font-weight="bold"' if bold else ""
    style = ' font-style="italic"' if italic else ""
    out = []
    for n, line in enumerate(lines):
        out.append(
            f'<text x="{x:.1f}" y="{y + n * size * line_gap:.1f}" font-family="{FONT}" font-size="{size}"'
            f' text-anchor="{anchor}" fill="{colour}"{weight}{style}>{escape(line)}</text>'
        )
    return "".join(out)


def _svg(width: float, height: float, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.0f} {height:.0f}"><rect width="100%" height="100%" fill="#ffffff"/>{body}</svg>'
    )


def _arrow_head(x: float, y: float, direction: str, colour: str = INK_SOFT, size: float = 7.0) -> str:
    if direction == "right":
        pts = f"{x},{y} {x - size},{y - size / 1.8} {x - size},{y + size / 1.8}"
    else:  # down
        pts = f"{x},{y} {x - size / 1.8},{y - size} {x + size / 1.8},{y - size}"
    return f'<polygon points="{pts}" fill="{colour}"/>'


def _legend(items: list[tuple[str, str]], x: float, y: float, size: float = 11, swatch: str = "box") -> tuple[str, float]:
    """Single-row legend; returns (svg, width used)."""
    out, cx = [], x
    for colour, label in items:
        if swatch == "box":
            out.append(f'<rect x="{cx:.1f}" y="{y - 9:.1f}" width="12" height="12" rx="3" fill="{_tint(colour, 0.75)}" stroke="{_shade(colour)}" stroke-width="1.2"/>')
        else:
            out.append(f'<rect x="{cx:.1f}" y="{y - 8:.1f}" width="16" height="10" rx="3" fill="{colour}"/>')
        out.append(_text(cx + 20, y + 1, [label], size, anchor="start", colour=INK))
        cx += 20 + text_width(label, size) + 22
    return "".join(out), cx - x


# ---------------------------------------------------------------- flow (architecture / pipeline)


def _layers(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[list[str]]:
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_nodes_from(n["id"] for n in nodes)
    for edge in edges:
        a, b = edge["from"], edge["to"]
        if a in graph and b in graph and a != b and not nx.has_path(graph, b, a):
            graph.add_edge(a, b)
    order = {n["id"]: i for i, n in enumerate(nodes)}
    return [sorted(layer, key=order.get) for layer in nx.topological_generations(graph)]


def flow_svg(spec: dict[str, Any]) -> str:
    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    by_id = {n["id"]: n for n in nodes}
    layers = _layers(nodes, edges)
    size = 12.5
    horizontal = len(layers) <= 4 and max((len(layer) for layer in layers), default=1) <= 4
    box_w = 146.0 if horizontal else 168.0
    gap_main = 52.0 if horizontal else 40.0  # between layers
    gap_cross = 18.0 if horizontal else 26.0  # between boxes of one layer
    margin = 16.0

    wrapped = {n["id"]: wrap(n["label"], box_w - 18, size, max_lines=4) for n in nodes}
    heights = {nid: len(lines) * size * 1.25 + 18 for nid, lines in wrapped.items()}

    pos: dict[str, tuple[float, float, float, float]] = {}  # x, y, w, h
    if horizontal:
        col_heights = [sum(heights[n] for n in layer) + gap_cross * (len(layer) - 1) for layer in layers]
        inner_h = max(col_heights or [60.0])
        for li, layer in enumerate(layers):
            x = margin + li * (box_w + gap_main)
            y = margin + (inner_h - col_heights[li]) / 2
            for nid in layer:
                pos[nid] = (x, y, box_w, heights[nid])
                y += heights[nid] + gap_cross
        width = margin * 2 + len(layers) * box_w + (len(layers) - 1) * gap_main
        height = margin * 2 + inner_h
    else:
        row_h = [max(heights[n] for n in layer) for layer in layers]
        row_w = [len(layer) * box_w + (len(layer) - 1) * gap_cross for layer in layers]
        inner_w = max(row_w or [box_w])
        y = margin
        for li, layer in enumerate(layers):
            x = margin + (inner_w - row_w[li]) / 2
            for nid in layer:
                pos[nid] = (x, y, box_w, row_h[li])
                x += box_w + gap_cross
            y += row_h[li] + gap_main
        width = margin * 2 + inner_w
        height = y - gap_main + margin

    layer_of = {nid: li for li, layer in enumerate(layers) for nid in layer}
    # Edges that skip a layer are routed around the diagram so they never cross a box.
    skips = [e for e in edges if e.get("from") in pos and e.get("to") in pos
             and layer_of[e["to"]] - layer_of[e["from"]] > 1]
    lane = 0.0
    if skips:
        lane = (width - margin) + 6 if not horizontal else (height - margin) + 6
        label_room = max((text_width(e.get("label") or "", 10) / 2 + 6 for e in skips if e.get("label")), default=0.0)
        if horizontal:
            height += 18 + 22 * len(skips) + (8 if label_room else 0)
        else:
            width += 18 + 22 * len(skips) + label_room

    body: list[str] = []
    label_layer: list[str] = []
    for edge in edges:
        a, b = edge.get("from"), edge.get("to")
        if a not in pos or b not in pos:
            continue
        ax, ay, aw, ah = pos[a]
        bx, by, bw, bh = pos[b]
        if edge in skips:
            k = skips.index(edge)
            out = lane + 12 + 22 * k
            if horizontal:
                x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by + bh + 1
                body.append(f'<path d="M{x1:.1f},{y1:.1f} C{x1:.1f},{out:.1f} {x2:.1f},{out:.1f} {x2:.1f},{y2 + 6:.1f}" fill="none" stroke="{INK_SOFT}" stroke-width="1.6"/>')
                body.append(f'<polygon points="{x2},{y2} {x2 - 3.9},{y2 + 7} {x2 + 3.9},{y2 + 7}" fill="{INK_SOFT}"/>')
                lx, ly = (x1 + x2) / 2, y1 + (out - y1) * 0.75
            else:
                x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx + bw + 1, by + bh / 2
                body.append(f'<path d="M{x1:.1f},{y1:.1f} C{out:.1f},{y1:.1f} {out:.1f},{y2:.1f} {x2 + 6:.1f},{y2:.1f}" fill="none" stroke="{INK_SOFT}" stroke-width="1.6"/>')
                body.append(f'<polygon points="{x2},{y2} {x2 + 7},{y2 - 3.9} {x2 + 7},{y2 + 3.9}" fill="{INK_SOFT}"/>')
                lx, ly = x1 + (out - x1) * 0.75, (y1 + y2) / 2
            label = (edge.get("label") or "").strip()
            if label:
                lw = text_width(label, 10) + 8
                label_layer.append(f'<rect x="{lx - lw / 2:.1f}" y="{ly - 9:.1f}" width="{lw:.1f}" height="13" rx="3" fill="#ffffff" opacity="0.92"/>')
                label_layer.append(_text(lx, ly + 1, [label], 10, colour=INK_SOFT, italic=True))
            continue
        if horizontal:
            if bx <= ax:
                continue
            x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx - 1, by + bh / 2
            mid = (x1 + x2) / 2
            body.append(f'<path d="M{x1:.1f},{y1:.1f} C{mid:.1f},{y1:.1f} {mid:.1f},{y2:.1f} {x2 - 6:.1f},{y2:.1f}" fill="none" stroke="{INK_SOFT}" stroke-width="1.6"/>')
            body.append(_arrow_head(x2, y2, "right"))
        else:
            if by <= ay:
                continue
            x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by - 1
            mid = (y1 + y2) / 2
            body.append(f'<path d="M{x1:.1f},{y1:.1f} C{x1:.1f},{mid:.1f} {x2:.1f},{mid:.1f} {x2:.1f},{y2 - 6:.1f}" fill="none" stroke="{INK_SOFT}" stroke-width="1.6"/>')
            body.append(_arrow_head(x2, y2, "down"))
        label = (edge.get("label") or "").strip()
        if label:
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
            lw = text_width(label, 10) + 8
            label_layer.append(f'<rect x="{lx - lw / 2:.1f}" y="{ly - 9:.1f}" width="{lw:.1f}" height="13" rx="3" fill="#ffffff" opacity="0.92"/>')
            label_layer.append(_text(lx, ly + 1, [label], 10, colour=INK_SOFT, italic=True))

    roles_used: list[str] = []
    for nid, (x, y, w, h) in pos.items():
        role = by_id[nid].get("group") or "process"
        colour = ROLE_COLOURS.get(role, ROLE_COLOURS["process"])
        if role not in roles_used:
            roles_used.append(role)
        body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="7" fill="{_tint(colour)}" stroke="{_shade(colour)}" stroke-width="1.4"/>')
        lines = wrapped[nid]
        first = y + h / 2 - (len(lines) - 1) * size * 1.25 / 2 + size * 0.36
        body.append(_text(x + w / 2, first, lines, size))

    legend = ""
    if len(roles_used) >= 2:
        ordered = [r for r in ROLE_COLOURS if r in roles_used]
        legend, used = _legend([(ROLE_COLOURS[r], ROLE_LABELS[r]) for r in ordered], 0, 0)
        legend_x = max(margin, (width - used) / 2)
        legend = f'<g transform="translate({legend_x:.1f},{height + 10:.1f})">{legend}</g>'
        height += 26
    return _svg(width, height, "".join(body) + "".join(label_layer) + legend)


# ---------------------------------------------------------------- gap map


def gapmap_svg(spec: dict[str, Any], cite: CiteFn) -> str:
    size = 12.0
    col_w, centre_w, width = 214.0, 196.0, 700.0
    left_x, right_x = 14.0, width - 14.0 - col_w
    centre_x = (width - centre_w) / 2
    gap_colour, open_colour, done_colour = SERIES[1], SERIES[7], SERIES[5]
    header_y = 22.0
    top = 44.0

    def column(items: list[tuple[list[str], str]]) -> list[float]:
        return [len(lines) * size * 1.25 + (size * 1.25 if sub else 0) + 16 for lines, sub in items]

    addressed = [(wrap(a["label"], col_w - 20, size, max_lines=3), cite(a.get("keys") or [])) for a in spec.get("addressed") or []]
    open_items = [(wrap(o, col_w - 20, size, max_lines=3), "") for o in spec.get("open") or []]
    left_h, right_h = column(addressed), column(open_items)
    gap = 14.0
    inner_h = max(sum(left_h) + gap * (len(left_h) - 1), sum(right_h) + gap * (len(right_h) - 1), 90.0)
    height = top + inner_h + 20

    centre_lines = wrap(spec.get("center") or "Research gap", centre_w - 24, 13, bold=True, max_lines=5)
    centre_h = len(centre_lines) * 13 * 1.25 + 34
    centre_y = top + (inner_h - centre_h) / 2

    body = [
        _text(left_x + col_w / 2, header_y, ["Addressed in prior work"], 12, bold=True),
        _text(right_x + col_w / 2, header_y, ["Open: targeted by this proposal"], 12, bold=True),
    ]

    def place(items: list[tuple[list[str], str]], heights: list[float], x: float, colour: str, dashed: bool) -> None:
        total = sum(heights) + gap * (len(heights) - 1)
        y = top + (inner_h - total) / 2
        for (lines, sub), h in zip(items, heights):
            dash = ' stroke-dasharray="5,3"' if dashed else ""
            # connector to the centre box
            cy = y + h / 2
            if x < centre_x:
                x1, x2 = x + col_w, centre_x
            else:
                x1, x2 = x, centre_x + centre_w
            mid = (x1 + x2) / 2
            ty = centre_y + centre_h / 2
            body.append(f'<path d="M{x1:.1f},{cy:.1f} C{mid:.1f},{cy:.1f} {mid:.1f},{ty:.1f} {x2:.1f},{ty:.1f}" fill="none" stroke="{_shade(colour)}" stroke-width="1.3"{dash} opacity="0.8"/>')
            body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{col_w:.1f}" height="{h:.1f}" rx="7" fill="{_tint(colour, 0.88)}" stroke="{_shade(colour)}" stroke-width="1.3"{dash}/>')
            first = y + 8 + size
            body.append(_text(x + col_w / 2, first, lines, size))
            if sub:
                body.append(_text(x + col_w / 2, first + len(lines) * size * 1.25, [sub], 11, colour=INK_SOFT))
            y += h + gap

    place(addressed, left_h, left_x, done_colour, dashed=False)
    place(open_items, right_h, right_x, open_colour, dashed=True)
    body.append(f'<rect x="{centre_x:.1f}" y="{centre_y:.1f}" width="{centre_w:.1f}" height="{centre_h:.1f}" rx="10" fill="{_tint(gap_colour, 0.8)}" stroke="{_shade(gap_colour)}" stroke-width="1.8"/>')
    body.append(_text(centre_x + centre_w / 2, centre_y + 17, ["RESEARCH GAP"], 10, bold=True, colour=INK_SOFT))
    body.append(_text(centre_x + centre_w / 2, centre_y + 22 + 13, centre_lines, 13, bold=True))
    return _svg(width, height, "".join(body))


# ---------------------------------------------------------------- gantt (work plan)


def gantt_svg(spec: dict[str, Any]) -> str:
    tasks = spec.get("tasks") or []
    months = max([int(t["end"]) for t in tasks] + [int(spec.get("months") or 0), 6])
    size = 11.5
    label_w, width = 218.0, 700.0
    plot_x, plot_w = label_w + 10, width - label_w - 10 - 16
    row_h, bar_h, top = 26.0, 14.0, 30.0
    unit = plot_w / months

    phases: list[str] = []
    for task in tasks:
        phase = task.get("phase") or "Plan"
        if phase not in phases:
            phases.append(phase)
    colour_of = {p: SERIES[i % len(SERIES)] for i, p in enumerate(phases)}

    height = top + row_h * len(tasks) + 34
    body: list[str] = []
    step = 1 if months <= 12 else (2 if months <= 24 else 3)
    for m in range(0, months + 1):
        x = plot_x + m * unit
        body.append(f'<line x1="{x:.1f}" y1="{top - 6:.1f}" x2="{x:.1f}" y2="{top + row_h * len(tasks):.1f}" stroke="{GRID}" stroke-width="1"/>')
        if m < months and m % step == 0:
            body.append(_text(x + unit / 2, top - 11, [str(m + 1)], 10, colour=INK_SOFT))
    body.append(_text(plot_x + plot_w / 2, height - 30 + 8, ["Month"], 10.5, colour=INK_SOFT))
    for i, task in enumerate(tasks):
        y = top + i * row_h
        if i % 2 == 0:
            body.append(f'<rect x="0" y="{y:.1f}" width="{width:.0f}" height="{row_h:.1f}" fill="#f7f7f7"/>')
        label = wrap(task["label"], label_w - 8, size, max_lines=1)[0]
        body.append(_text(label_w, y + row_h / 2 + size * 0.36, [label], size, anchor="end"))
        x1 = plot_x + (int(task["start"]) - 1) * unit + 1
        w = max((int(task["end"]) - int(task["start"]) + 1) * unit - 2, 4)
        body.append(f'<rect x="{x1:.1f}" y="{y + (row_h - bar_h) / 2:.1f}" width="{w:.1f}" height="{bar_h:.1f}" rx="4" fill="{colour_of[task.get("phase") or "Plan"]}"/>')
    # Re-draw grid lines over the zebra stripes but under nothing else would hide bars; keep stripes first.
    stripes = [b for b in body if b.startswith('<rect x="0"')]
    others = [b for b in body if not b.startswith('<rect x="0"')]
    body = stripes + others
    if len(phases) >= 2:
        legend, used = _legend([(colour_of[p], p) for p in phases], 0, 0, swatch="bar")
        body.append(f'<g transform="translate({max(10.0, (width - used) / 2):.1f},{height - 6:.1f})">{legend}</g>')
        height += 8
    return _svg(width, height, "".join(body))


# ---------------------------------------------------------------- entry points


def figure_svg(visual: dict[str, Any], cite: CiteFn | None = None) -> str:
    cite = cite or (lambda keys: "")
    kind = visual.get("figure_type")
    spec = visual.get("spec") or {}
    if kind == "flow":
        return flow_svg(spec)
    if kind == "gapmap":
        return gapmap_svg(spec, cite)
    if kind == "gantt":
        return gantt_svg(spec)
    raise ValueError(f"Unknown figure type '{kind}'.")


def svg_to_png(svg: str, scale: float = 3.0) -> tuple[bytes, float, float]:
    """PNG bytes plus the SVG's own width/height (in px) for layout."""
    import pymupdf  # type: ignore[import-untyped]

    doc = pymupdf.open(stream=svg.encode("utf-8"), filetype="svg")
    try:
        page = doc[0]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return pix.tobytes("png"), page.rect.width, page.rect.height
    finally:
        doc.close()


def figure_png(visual: dict[str, Any], cite: CiteFn | None = None) -> tuple[bytes, float, float]:
    return svg_to_png(figure_svg(visual, cite))
