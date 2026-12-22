"""Figure extraction: captions, references, type hints, storage, pipeline."""

import pymupdf
import pytest

from ingestion.figures import config, pipeline, storage
from ingestion.figures.captions import (
    cited_figure_numbers,
    find_reference_sentences,
    guess_figure_type,
    parse_caption,
)
from ingestion.figures.detector import detect_figures


# ---------------------------------------------------------------- captions


@pytest.mark.parametrize("text, number", [
    ("Figure 3. Accuracy over epochs", 3),
    ("Fig. 12: Overview of the framework", 12),
    ("FIG 2 | Results", 2),
    ("Fig.8 Confusion matrix", 8),
    ("Figure IV. Pipeline", 4),
    ("Chart 2 - Monthly cases", 2),
    ("Diagram 1: System design", 1),
    ("Figure 5", 5),
])
def test_parse_caption_accepts_captions(text, number):
    parsed = parse_caption(text)
    assert parsed is not None
    assert parsed["number"] == number


@pytest.mark.parametrize("text", [
    "Figure 3 shows that accuracy improves.",  # body sentence
    "Diagram of the proposed system",            # no number
    "Table 2: Results",
    "In Fig. 3 we see",
    "",
])
def test_parse_caption_rejects_non_captions(text):
    assert parse_caption(text) is None


def test_parse_caption_joins_line_hyphenation_and_caps_length():
    parsed = parse_caption("Figure 1: The pro-\nposed archi-\ntecture. " + "Word. " * 200)
    assert parsed["text"].startswith("Figure 1: The proposed architecture.")
    assert len(parsed["text"]) <= 601


def test_reference_sentences_skip_caption_and_other_numbers():
    pages = [
        "Results are summarised. As shown in Fig. 3, accuracy rises with data. "
        "Figure 30 is unrelated. Figures 2 and 3 compare models.",
        "Figure 3. Accuracy versus training size.",
    ]
    sentences = find_reference_sentences(pages, 3, caption="Figure 3. Accuracy versus training size.")
    assert sentences == [
        "As shown in Fig. 3, accuracy rises with data.",
        "Figures 2 and 3 compare models.",
    ]


def test_reference_sentences_need_a_number():
    assert find_reference_sentences(["See Fig. 1."], None) == []


def test_cited_figure_numbers_lists_and_ranges():
    text = "As in Fig. 3 and Figures 5 and 6; see Fig 2a and Figs. 7-9."
    assert cited_figure_numbers(text) == [3, 5, 6, 2, 7, 8, 9]


@pytest.mark.parametrize("caption, expected", [
    ("Figure 1: Architecture of the proposed model", "architecture"),
    ("Fig. 2. Training loss curves", "line_chart"),
    ("Figure 4: Pie chart of class shares", "pie_chart"),
    ("Figure 5: t-SNE visualization of features", "scatter_plot"),
    ("Fig. 6 Sample chest X-ray images", "photo_or_medical_image"),
    ("Figure 7: Workflow of data collection", "diagram_flowchart"),
    ("Figure 8: Histogram of document lengths", "bar_chart"),
    ("Figure 9: Something else entirely", "other"),
    ("Fig. 6 Confusion matrix for COVID-19 vs. normal", "other"),
    ("Figure 1: Word clouds in four domains", "other"),
    (None, "other"),
])
def test_guess_figure_type(caption, expected):
    assert guess_figure_type(caption)[0] == expected


def test_error_bars_are_not_bar_charts():
    assert guess_figure_type("Figure 2: Accuracy over epochs with error bars")[0] == "line_chart"


# ---------------------------------------------------------------- detection


def _pdf_with_figure(path, caption="Figure 1: Accuracy of the models", add_logo=False):
    """One page with a vector chart, its caption and body text citing it."""
    document = pymupdf.open()
    for page_index in range(2):
        page = document.new_page(width=595, height=842)
        if page_index == 0:
            shape = page.new_shape()
            shape.draw_rect(pymupdf.Rect(100, 150, 450, 400))
            for offset in range(5):
                x = 130 + offset * 60
                shape.draw_rect(pymupdf.Rect(x, 400 - 40 * (offset + 1), x + 30, 400))
            shape.finish(color=(0, 0, 0), fill=(0.3, 0.5, 0.8))
            shape.commit()
            page.insert_text((100, 425), caption, fontsize=10)
            page.insert_text((60, 500), "As shown in Fig. 1, the second model is best.", fontsize=10)
        if add_logo:
            # Same small image on every page near the top: a logo.
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
            pixmap.set_rect(pixmap.irect, (200, 30, 30))
            page.insert_image(pymupdf.Rect(40, 20, 120, 60), pixmap=pixmap)
    document.save(path)
    document.close()
    return path


def test_detects_vector_chart_with_caption_and_reference(tmp_path):
    pdf = _pdf_with_figure(tmp_path / "chart.pdf", add_logo=True)
    figures = detect_figures(pdf)

    assert len(figures) == 1
    figure = figures[0]
    assert figure["page_number"] == 1
    assert figure["figure_number"] == 1
    assert figure["caption"].startswith("Figure 1: Accuracy")
    assert figure["referenced_by"] == ["As shown in Fig. 1, the second model is best."]
    assert figure["png"].startswith(b"\x89PNG")
    # The crop covers the chart but stops above the caption.
    assert figure["bbox"]["y0"] < 150 and figure["bbox"]["y1"] < 415


def test_vector_drawing_without_caption_is_ignored(tmp_path):
    pdf = _pdf_with_figure(tmp_path / "nocaption.pdf", caption="Some unrelated text")
    assert detect_figures(pdf) == []


def test_table_regions_are_not_figures(tmp_path):
    pdf = _pdf_with_figure(tmp_path / "table.pdf")
    tables = [{"page_number": 1, "coordinates": {"x0": 95, "y0": 145, "x1": 455, "y1": 405}}]
    assert detect_figures(pdf, tables=tables) == []


def test_tiny_figures_are_skipped(tmp_path, monkeypatch):
    pdf = _pdf_with_figure(tmp_path / "tiny.pdf")
    monkeypatch.setattr(config, "FIGURE_MIN_SIZE_PX", 5000)
    assert detect_figures(pdf) == []


# ------------------------------------------------------------------ storage


@pytest.fixture
def figure_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIGURE_STORAGE_DIR", tmp_path / "figures")
    return tmp_path / "figures"


DOC_ID = "0a6e0f4c-7f1c-4b5e-9a57-3f5b2a1c9d10"


def test_storage_names_writes_and_deletes(figure_dir):
    name = storage.figure_filename(DOC_ID, 4, 2)
    assert name == f"{DOC_ID}_p4_fig2.png"
    storage.write_figure(name, b"\x89PNG data")
    assert storage.resolve_figure_path(name) == (figure_dir / name).resolve()
    assert storage.delete_document_figures(DOC_ID) == 1
    assert storage.resolve_figure_path(name) is None


@pytest.mark.parametrize("name", [
    "../secret.png",
    f"{DOC_ID}_p1_fig1.png/../../x",
    "C:\\Windows\\win.ini",
    None,
])
def test_resolve_rejects_unsafe_names(figure_dir, name):
    assert storage.resolve_figure_path(name) is None


# ----------------------------------------------------------------- pipeline


def test_search_text_combines_caption_references_and_marks_data_approximate():
    text = pipeline.build_search_text({
        "figure_number": 2,
        "figure_type": "bar_chart",
        "page_number": 5,
        "caption": "Figure 2: Accuracy by model",
        "referenced_by": ["Fig. 2 shows BERT is best."],
        "data_json": {"columns": ["Model", "Accuracy"], "rows": [["BERT", 0.91]]},
    })
    assert text.startswith("Figure 2 (bar chart), page 5.")
    assert "Caption: Figure 2: Accuracy by model" in text
    assert "Referenced in text: Fig. 2 shows BERT is best." in text
    assert "Data (approximate, estimated from chart):" in text


def test_search_text_is_none_without_text():
    assert pipeline.build_search_text({"page_number": 1, "figure_type": "other"}) is None


def test_run_figure_stage_writes_files_and_embeds(tmp_path, figure_dir, monkeypatch):
    pdf = _pdf_with_figure(tmp_path / "chart.pdf")
    embedded = []

    def fake_embed(records):
        for record in records:
            if record["search_text"]:
                record["embedding"] = [0.0] * 768
                embedded.append(record["figure_index"])
        return len(embedded)

    monkeypatch.setattr(pipeline, "_embed", fake_embed)
    records = pipeline.run_figure_stage(DOC_ID, pdf, embed=True)

    assert len(records) == 1
    record = records[0]
    assert record["status"] == "extracted"
    assert record["figure_type"] == "other"
    assert record["image_path"] == f"{DOC_ID}_p1_fig1.png"
    assert "png" not in record
    assert (figure_dir / record["image_path"]).is_file()
    assert embedded == [1]


def test_run_figure_stage_never_raises(tmp_path, figure_dir, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("corrupt PDF")

    monkeypatch.setattr(pipeline, "detect_figures", broken)
    assert pipeline.run_figure_stage(DOC_ID, tmp_path / "x.pdf") is None


def test_run_figure_stage_keeps_figures_when_embedding_fails(tmp_path, figure_dir, monkeypatch):
    pdf = _pdf_with_figure(tmp_path / "chart.pdf")

    def broken_embed(records):
        raise RuntimeError("quota exhausted")

    monkeypatch.setattr(pipeline, "_embed", broken_embed)
    records = pipeline.run_figure_stage(DOC_ID, pdf, embed=True)
    assert len(records) == 1
    assert records[0]["embedding"] is None
    assert (figure_dir / records[0]["image_path"]).is_file()


def test_run_figure_stage_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FIGURE_EXTRACTION_ENABLED", False)
    assert pipeline.run_figure_stage(DOC_ID, tmp_path / "x.pdf") is None


def test_failed_write_marks_figure_failed(tmp_path, figure_dir, monkeypatch):
    pdf = _pdf_with_figure(tmp_path / "chart.pdf")

    def broken_write(name, data):
        raise OSError("disk full")

    monkeypatch.setattr(pipeline, "write_figure", broken_write)
    records = pipeline.run_figure_stage(DOC_ID, pdf, embed=False)
    assert records[0]["status"] == "failed"
    assert records[0]["image_path"] is None
    assert "disk full" in records[0]["error"]
