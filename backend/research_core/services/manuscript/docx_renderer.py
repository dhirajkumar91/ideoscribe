"""Publication-style DOCX rendering of a manuscript (python-docx).

Uses the shared paper model (``paper_document.build_paper``): title block, abstract with index
terms, numbered sections and sub-sections, numbered display equations, booktabs-style tables with
captions above, figures (drawn by ``figures.py``) with captions below, a reference list with
hanging labels, a running title in the header and page numbers in the footer.
"""

from __future__ import annotations

import io
from typing import Any

from research_core.services.manuscript.figures import figure_png
from research_core.services.manuscript.mathtext import Run, math_runs
from research_core.services.manuscript.paper_document import (  # re-exported for existing callers
    NUMERIC_STYLES,
    build_paper,
    citation_order,
    render_citations,
)
from research_core.services.manuscript.paper_markup import inline_runs

__all__ = ["NUMERIC_STYLES", "citation_order", "render_citations", "render_docx"]

FONT = "Times New Roman"


def _add_runs(paragraph: Any, runs: list[Run], *, size: float | None = None) -> None:
    from docx.shared import Pt

    for text, flags in runs:
        run = paragraph.add_run(text)
        if "b" in flags:
            run.bold = True
        if "i" in flags:
            run.italic = True
        if "sub" in flags:
            run.font.subscript = True
        if "sup" in flags:
            run.font.superscript = True
        if size:
            run.font.size = Pt(size)


def _set_cell_border(cell: Any, **edges: str) -> None:
    """edges: top/bottom = size in eighths of a point, for a single black rule."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge, size in edges.items():
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), size)
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "000000")
        borders.append(element)


def _apply_base_styles(document: Any) -> None:
    from docx.shared import Pt, RGBColor

    normal = document.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.15
    for name, size, italic in (("Title", 17, False), ("Heading 1", 12.5, False), ("Heading 2", 11, True), ("Heading 3", 11, True)):
        style = document.styles[name]
        style.font.name = FONT
        style.font.size = Pt(size)
        style.font.bold = name != "Heading 3"
        style.font.italic = italic
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(12 if name == "Heading 1" else 8)
        style.paragraph_format.space_after = Pt(4)
    for section in document.sections:
        section.left_margin = section.right_margin = Pt(68)
        section.top_margin = section.bottom_margin = Pt(68)


def _header_footer(document: Any, running_title: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    section = document.sections[0]
    section.different_first_page_header_footer = True
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = header.add_run(running_title)
    run.italic = True
    run.font.size = Pt(8.5)

    for footer in (section.footer, section.first_page_footer):
        paragraph = footer.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run()
        run.font.size = Pt(9)
        for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
            if tag:
                field = OxmlElement("w:fldChar")
                field.set(qn("w:fldCharType"), tag)
                run._r.append(field)
            else:
                instr = OxmlElement("w:instrText")
                instr.set(qn("xml:space"), "preserve")
                instr.text = text
                run._r.append(instr)


def _add_table(document: Any, block: dict[str, Any]) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    if block.get("number") or block.get("caption"):
        caption = document.add_paragraph()
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        caption.paragraph_format.space_before = Pt(8)
        caption.paragraph_format.keep_with_next = True
        if block.get("number"):
            label = caption.add_run(f"Table {block['number']}. ")
            label.bold = True
            label.font.size = Pt(9.5)
        _add_runs(caption, inline_runs(block.get("caption") or ""), size=9.5)

    columns = block["columns"]
    table = document.add_table(rows=1 + len(block["rows"]), cols=len(columns))
    table.autofit = True
    for c, name in enumerate(columns):
        cell = table.rows[0].cells[c]
        cell.paragraphs[0].paragraph_format.space_after = Pt(1)
        _add_runs(cell.paragraphs[0], [(t, f | {"b"}) for t, f in inline_runs(name)], size=9)
        _set_cell_border(cell, top="12", bottom="6")
    for r, row in enumerate(block["rows"], start=1):
        cells = list(row) + [""] * (len(columns) - len(row))
        for c, value in enumerate(cells[: len(columns)]):
            cell = table.rows[r].cells[c]
            cell.paragraphs[0].paragraph_format.space_after = Pt(1)
            _add_runs(cell.paragraphs[0], inline_runs(str(value)), size=9)
            if r == len(block["rows"]):
                _set_cell_border(cell, bottom="12")
    document.add_paragraph().paragraph_format.space_after = Pt(2)


def _add_figure(document: Any, block: dict[str, Any], cite_keys: Any) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    try:
        png, w, h = figure_png(block["visual"], cite_keys)
    except Exception:  # noqa: BLE001 - a broken spec must not break the export
        return
    scale = min(452.0 / w, 0.74, 400.0 / h)  # points; 452pt = text width
    picture = document.add_paragraph()
    picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture.paragraph_format.keep_with_next = True
    picture.paragraph_format.space_before = Pt(8)
    picture.add_run().add_picture(io.BytesIO(png), width=Pt(w * scale))
    caption = document.add_paragraph()
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.space_after = Pt(10)
    label = caption.add_run(f"Fig. {block['number']}. ")
    label.bold = True
    label.font.size = Pt(9.5)
    _add_runs(caption, inline_runs(block.get("caption") or ""), size=9.5)


def _add_equation(document: Any, block: dict[str, Any]) -> None:
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Pt

    paragraph = document.add_paragraph()
    stops = paragraph.paragraph_format.tab_stops
    stops.add_tab_stop(Pt(226), WD_TAB_ALIGNMENT.CENTER)
    stops.add_tab_stop(Pt(452), WD_TAB_ALIGNMENT.RIGHT)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(6)
    paragraph.add_run("\t")
    _add_runs(paragraph, math_runs(block["latex"]))
    paragraph.add_run(f"\t({block['number']})")


def _add_list(document: Any, block: dict[str, Any]) -> None:
    base = "List Bullet" if block["t"] == "ul" else "List Number"
    for level, text in block["items"]:
        try:
            paragraph = document.add_paragraph(style=f"{base} 2" if level else base)
        except KeyError:
            paragraph = document.add_paragraph(style=base)
        _add_runs(paragraph, inline_runs(text))


def render_docx(
    *,
    title: str,
    abstract: str,
    keywords: list[str],
    sections: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    citation_style: str,
    visuals: list[dict[str, Any]] | None = None,
    authors: str = "",
    affiliation: str = "",
    manuscript_type: str = "",
    target_venue: str = "",
    draft: bool = False,
) -> bytes:
    import docx  # type: ignore[import-untyped]
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    paper = build_paper(
        title=title, abstract=abstract, keywords=keywords, sections=sections, citations=citations,
        citation_style=citation_style, visuals=visuals, authors=authors, affiliation=affiliation,
        manuscript_type=manuscript_type, target_venue=target_venue, draft=draft,
    )
    document = docx.Document()
    _apply_base_styles(document)
    running = paper["title"] if len(paper["title"]) <= 90 else paper["title"][:88] + "…"
    _header_footer(document, f"DRAFT (not approved) · {running}" if paper.get("draft") else running)
    document.core_properties.title = paper["title"]
    document.core_properties.author = paper["authors"] or ""
    document.core_properties.keywords = ", ".join(paper["keywords"])

    heading = document.add_paragraph(style="Title")
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.add_run(paper["title"])
    for text, italic, size in ((paper["authors"], False, 11.5), (paper["affiliation"], True, 9.5)):
        if text:
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_after = Pt(2)
            run = paragraph.add_run(text)
            run.italic = italic
            run.font.size = Pt(size)
    tag = paper["doc_type"].upper()
    if paper["target_venue"]:
        tag = f"{tag} · PREPARED FOR {paper['target_venue'].upper()}".strip(" ·")
    if paper.get("draft"):
        tag = f"DRAFT · NOT YET APPROVED · {tag}".strip(" ·")
    if tag:
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(tag)
        run.font.size = Pt(8.5)
        run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    if paper["abstract"]:
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        paragraph.paragraph_format.space_before = Pt(10)
        label = paragraph.add_run("Abstract—")
        label.bold = label.italic = True
        label.font.size = Pt(10)
        _add_runs(paragraph, inline_runs(paper["abstract"]), size=10)
    if paper["keywords"]:
        paragraph = document.add_paragraph()
        label = paragraph.add_run(f"{paper['keywords_label']}—")
        label.bold = label.italic = True
        label.font.size = Pt(10)
        run = paragraph.add_run(", ".join(paper["keywords"]) + ".")
        run.font.size = Pt(10)

    for sec in paper["sections"]:
        document.add_heading(f"{sec['number']}. {sec['title']}" if sec["number"] else sec["title"], level=1)
        previous = "heading"
        for block in sec["blocks"]:
            kind = block["t"]
            if kind == "p":
                paragraph = document.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                if previous == "p":
                    paragraph.paragraph_format.first_line_indent = Pt(14)
                _add_runs(paragraph, inline_runs(block["text"]))
            elif kind == "h3":
                label = f"{block['number']} " if block.get("number") else ""
                document.add_heading(f"{label}{block['text']}", level=2)
            elif kind == "h4":
                document.add_heading(block["text"], level=3)
            elif kind in {"ul", "ol"}:
                _add_list(document, block)
            elif kind == "eq":
                _add_equation(document, block)
            elif kind == "table":
                _add_table(document, block)
            elif kind == "figure":
                _add_figure(document, block, paper["cite_keys"])
            previous = kind

    if paper["references"]:
        document.add_heading("References", level=1)
        for ref in paper["references"]:
            paragraph = document.add_paragraph()
            fmt = paragraph.paragraph_format
            fmt.space_after = Pt(3)
            if ref["label"]:
                fmt.left_indent = Pt(28)
                fmt.first_line_indent = Pt(-28)
                fmt.tab_stops.add_tab_stop(Pt(28))
                run = paragraph.add_run(f"{ref['label']}\t")
                run.font.size = Pt(9.5)
            else:
                fmt.left_indent = Pt(18)
                fmt.first_line_indent = Pt(-18)
            run = paragraph.add_run(ref["text"])
            run.font.size = Pt(9.5)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
