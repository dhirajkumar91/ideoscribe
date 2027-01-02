"""Publication-style PDF of a manuscript, typeset with PyMuPDF's HTML engine (``pymupdf.Story``).

Single-column preprint layout on A4: title block, boxed abstract with index terms, numbered
sections and sub-sections, justified serif text, numbered display equations, booktabs-style tables
with captions above, figures with captions below, a reference list with hanging labels, a running
title and page numbers. Full Unicode (dashes, Greek, math symbols, accents) through MuPDF's fonts.
"""

from __future__ import annotations

import html
import io
from typing import Any

from research_core.services.manuscript.figures import figure_png
from research_core.services.manuscript.mathtext import Run, math_runs
from research_core.services.manuscript.paper_markup import inline_runs

PAGE_W, PAGE_H = 595.0, 842.0  # A4 in points
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 64.0, 66.0, 62.0
TEXT_W = PAGE_W - 2 * MARGIN_X

CSS = """
body { font-family: serif; font-size: 10.4pt; line-height: 1.32; color: #111; }
p { text-align: justify; margin: 0 0 4pt 0; }
p.indent { text-indent: 14pt; }
.title { font-size: 17pt; font-weight: bold; text-align: center; line-height: 1.2; margin: 0 0 8pt 0; }
.authors { font-size: 11pt; text-align: center; margin: 0 0 1pt 0; }
.affil { font-size: 9.2pt; font-style: italic; text-align: center; margin: 0 0 3pt 0; color: #333; }
.doctype { font-size: 8.6pt; text-align: center; letter-spacing: 1pt; color: #555; margin: 2pt 0 12pt 0; }
.abstract { font-size: 9.4pt; line-height: 1.3; }
.kw { font-size: 9.4pt; margin-top: 3pt; }
h2 { font-size: 11.6pt; font-weight: bold; margin: 13pt 0 5pt 0; }
h3 { font-size: 10.4pt; font-weight: bold; font-style: italic; margin: 9pt 0 3pt 0; }
h4 { font-size: 10.4pt; font-style: italic; font-weight: normal; margin: 6pt 0 2pt 0; }
ul, ol { margin: 2pt 0 5pt 0; }
li { text-align: justify; margin: 0 0 2pt 0; }
.cap { font-size: 8.8pt; text-align: center; margin: 4pt 12pt 10pt 12pt; }
.tcap { font-size: 8.8pt; text-align: center; margin: 9pt 12pt 4pt 12pt; }
table.data { font-size: 8.3pt; line-height: 1.22; width: 100%; margin: 0 0 10pt 0; border-collapse: collapse; }
table.data th { text-align: left; font-weight: bold; padding: 3pt 4pt; border-top: 1pt solid #000; border-bottom: 0.6pt solid #000; }
table.data td { text-align: left; padding: 2.5pt 4pt; vertical-align: top; }
table.data tr.last td { border-bottom: 1pt solid #000; }
table.eq { width: 100%; margin: 4pt 0 6pt 0; }
p.ref { font-size: 9pt; line-height: 1.25; margin: 0 0 3pt 0; text-align: left; }
"""


def _esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def runs_html(runs: list[Run]) -> str:
    out = []
    for text, flags in runs:
        piece = _esc(text)
        if "sub" in flags:
            piece = f"<sub>{piece}</sub>"
        if "sup" in flags:
            piece = f"<sup>{piece}</sup>"
        if "i" in flags:
            piece = f"<i>{piece}</i>"
        if "b" in flags:
            piece = f"<b>{piece}</b>"
        out.append(piece)
    return "".join(out)


def inline_html(text: str) -> str:
    return runs_html(inline_runs(text))


def _list_html(tag: str, items: list[tuple[int, str]]) -> str:
    out = [f"<{tag}>"]
    open_nested = False
    for level, text in items:
        if level and not open_nested:
            out.append(f"<{tag}>")
            open_nested = True
        elif not level and open_nested:
            out.append(f"</{tag}>")
            open_nested = False
        out.append(f"<li>{inline_html(text)}</li>")
    if open_nested:
        out.append(f"</{tag}>")
    out.append(f"</{tag}>")
    return "".join(out)


def _table_html(block: dict[str, Any]) -> str:
    out = []
    if block.get("number") or block.get("caption"):
        label = f"<b>Table {block['number']}.</b> " if block.get("number") else ""
        out.append(f'<p class="tcap">{label}{inline_html(block.get("caption") or "")}</p>')
    out.append('<table class="data"><tr>')
    out.extend(f"<th>{inline_html(c)}</th>" for c in block["columns"])
    out.append("</tr>")
    rows = block["rows"]
    for n, row in enumerate(rows):
        cls = ' class="last"' if n == len(rows) - 1 else ""
        cells = list(row) + [""] * (len(block["columns"]) - len(row))
        out.append(f"<tr{cls}>" + "".join(f"<td>{inline_html(c)}</td>" for c in cells[: len(block["columns"])]) + "</tr>")
    out.append("</table>")
    return "".join(out)


def build_html(paper: dict[str, Any], archive: Any) -> str:
    parts: list[str] = [f'<p class="title">{_esc(paper["title"])}</p>']
    if paper["authors"]:
        parts.append(f'<p class="authors">{_esc(paper["authors"])}</p>')
    if paper["affiliation"]:
        parts.append(f'<p class="affil">{_esc(paper["affiliation"])}</p>')
    tag = paper["doc_type"].upper() if paper["doc_type"] else ""
    if paper["target_venue"]:
        tag = f"{tag} · PREPARED FOR {paper['target_venue'].upper()}" if tag else f"PREPARED FOR {paper['target_venue'].upper()}"
    if paper.get("draft"):
        tag = f"DRAFT · NOT YET APPROVED · {tag}" if tag else "DRAFT · NOT YET APPROVED"
    parts.append(f'<p class="doctype">{_esc(tag)}</p>' if tag else '<p class="doctype"> </p>')

    if paper["abstract"]:
        parts.append(
            '<table style="width:100%;border-top:0.8pt solid #000;border-bottom:0.8pt solid #000;margin:0 0 6pt 0">'
            '<tr><td style="padding:6pt 2pt">'
            f'<p class="abstract"><b><i>Abstract</i></b>—{inline_html(paper["abstract"])}</p>'
        )
        if paper["keywords"]:
            parts.append(f'<p class="kw"><b><i>{paper["keywords_label"]}</i></b>—{_esc(", ".join(paper["keywords"]))}.</p>')
        parts.append("</td></tr></table>")

    figure_index = 0
    for sec in paper["sections"]:
        heading = f'{sec["number"]}. {sec["title"]}' if sec["number"] else sec["title"]
        parts.append(f"<h2>{_esc(heading)}</h2>")
        previous = "heading"
        for block in sec["blocks"]:
            kind = block["t"]
            if kind == "p":
                cls = ' class="indent"' if previous == "p" else ""
                parts.append(f"<p{cls}>{inline_html(block['text'])}</p>")
            elif kind == "h3":
                label = f"{block['number']} " if block.get("number") else ""
                parts.append(f"<h3>{_esc(label)}{inline_html(block['text'])}</h3>")
            elif kind == "h4":
                parts.append(f"<h4>{inline_html(block['text'])}</h4>")
            elif kind in {"ul", "ol"}:
                parts.append(_list_html(kind, block["items"]))
            elif kind == "eq":
                parts.append(
                    '<table class="eq"><tr><td style="width:8%"></td>'
                    f'<td style="width:84%;text-align:center">{runs_html(math_runs(block["latex"]))}</td>'
                    f'<td style="width:8%;text-align:right">({block["number"]})</td></tr></table>'
                )
            elif kind == "table":
                parts.append(_table_html(block))
            elif kind == "figure":
                try:
                    png, w, h = figure_png(block["visual"], paper["cite_keys"])
                except Exception:  # noqa: BLE001 - a broken spec must not break the export
                    continue
                figure_index += 1
                name = f"figure-{figure_index}.png"
                archive.add(png, name)
                scale = min(TEXT_W / w, 0.74, 400.0 / h)
                parts.append(
                    f'<p style="text-align:center;margin:8pt 0 0 0"><img src="{name}" width="{w * scale:.0f}" '
                    f'height="{h * scale:.0f}"/></p>'
                )
                parts.append(f'<p class="cap"><b>Fig. {block["number"]}.</b> {inline_html(block["caption"])}</p>')
            previous = kind

    if paper["references"]:
        parts.append("<h2>References</h2>")
        for ref in paper["references"]:
            if ref["label"]:
                parts.append(f'<p class="ref" style="margin-left:26pt;text-indent:-26pt">{_esc(ref["label"])}'
                             f'&#160;&#160;&#160;{_esc(ref["text"])}</p>')
            else:
                parts.append(f'<p class="ref" style="margin-left:18pt;text-indent:-18pt">{_esc(ref["text"])}</p>')
    return "".join(parts)


def _running_title(title: str, limit: int = 90) -> str:
    return title if len(title) <= limit else title[: limit - 1].rsplit(" ", 1)[0] + "…"


def render_pdf(paper: dict[str, Any]) -> bytes:
    import pymupdf  # type: ignore[import-untyped]

    archive = pymupdf.Archive()
    story = pymupdf.Story(html=build_html(paper, archive), user_css=CSS, archive=archive)
    out = io.BytesIO()
    writer = pymupdf.DocumentWriter(out)
    page_rect = pymupdf.Rect(0, 0, PAGE_W, PAGE_H)
    content = pymupdf.Rect(MARGIN_X, MARGIN_TOP, PAGE_W - MARGIN_X, PAGE_H - MARGIN_BOTTOM)
    more = 1
    while more:
        device = writer.begin_page(page_rect)
        more, _ = story.place(content)
        story.draw(device)
        writer.end_page()
    writer.close()

    doc = pymupdf.open(stream=out.getvalue(), filetype="pdf")
    running = html.escape(_running_title(paper["title"]))
    for index, page in enumerate(doc):
        if index > 0:
            page.insert_htmlbox(
                pymupdf.Rect(MARGIN_X, 30, PAGE_W - MARGIN_X, 48),
                f'<p style="font-family:serif;font-size:8pt;font-style:italic;text-align:right;color:#444">{running}</p>',
            )
            page.draw_line((MARGIN_X, 49), (PAGE_W - MARGIN_X, 49), color=(0.6, 0.6, 0.6), width=0.4)
        if paper.get("draft"):
            page.insert_htmlbox(
                pymupdf.Rect(MARGIN_X, 30, PAGE_W / 2, 48),
                '<p style="font-family:sans-serif;font-size:7.5pt;font-weight:bold;color:#b23a3a">'
                "DRAFT · not approved</p>",
            )
        page.insert_htmlbox(
            pymupdf.Rect(MARGIN_X, PAGE_H - 44, PAGE_W - MARGIN_X, PAGE_H - 28),
            f'<p style="font-family:serif;font-size:8.5pt;text-align:center;color:#444">{index + 1}</p>',
        )
    doc.set_metadata({"title": paper["title"], "author": paper.get("authors") or "", "creator": "Ideoscribe",
                      "producer": "Ideoscribe manuscript exporter", "keywords": ", ".join(paper.get("keywords") or []),
                      "creationDate": "", "modDate": ""})
    data = doc.tobytes(garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return data
