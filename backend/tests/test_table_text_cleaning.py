from ingestion.extraction.pdf_extractor import clean_table_text, normalize_table_cell


def test_normalize_cell_restores_case_boundaries():
    assert normalize_table_cell("fooBar") == "foo Bar"
    assert normalize_table_cell("datasetA") == "dataset A"
    assert normalize_table_cell("loadPDF") == "load PDF"


def test_normalize_cell_preserves_acronyms():
    assert normalize_table_cell("PhD stays intact") == "PhD stays intact"
    assert normalize_table_cell("McDonald") == "McDonald"
    assert normalize_table_cell("XMLParser") == "XMLParser"


def test_normalize_cell_segments_long_run_on_words():
    assert (
        normalize_table_cell("Supervisedlearningrequiresatrainingdataset")
        == "Supervised learning requires a training dataset"
    )
    assert (
        normalize_table_cell("groupofelementsthatsharecommonproperties")
        == "group of elements that share common properties"
    )


def test_normalize_cell_short_words_untouched():
    assert normalize_table_cell("dataset") == "dataset"
    assert normalize_table_cell("internationalization") == "internationalization"


def test_normalize_cell_paren_spacing():
    assert normalize_table_cell(")the") == ") the"
    assert normalize_table_cell("]and") == "] and"
    assert normalize_table_cell("word(abc") == "word (abc"


def test_normalize_cell_repeated_punctuation():
    assert normalize_table_cell("and,,,classification") == "and, classification"
    assert normalize_table_cell("specify,,,a goal") == "specify, a goal"
    assert normalize_table_cell("price..5") == "price.5"
    assert normalize_table_cell("a...b") == "a.b"


def test_normalize_cell_broken_comma_period():
    assert normalize_table_cell("they., are") == "they. are"
    assert normalize_table_cell("x,.y") == "x, y"


def test_normalize_cell_space_after_punctuation():
    assert normalize_table_cell("a,b") == "a, b"
    assert normalize_table_cell("a;b") == "a; b"
    assert normalize_table_cell("end. next") == "end. next"


def test_normalize_cell_protects_decimals():
    assert normalize_table_cell("0.05") == "0.05"
    assert normalize_table_cell("value 0.003 and 88.5% kept") == "value 0.003 and 88.5% kept"
    assert normalize_table_cell("3.14") == "3.14"


def test_normalize_cell_protects_urls():
    assert normalize_table_cell("http://example.com/path?q=1") == "http://example.com/path?q=1"
    assert normalize_table_cell("www.example.com/page") == "www.example.com/page"


def test_normalize_cell_protects_abbreviations():
    assert normalize_table_cell("e.g. test") == "e.g. test"


def test_normalize_cell_removes_space_before_punctuation():
    assert normalize_table_cell("word , end ;") == "word, end;"


def test_normalize_cell_collapses_whitespace():
    assert normalize_table_cell("line1\nline2\tline3") == "line1 line2 line3"
    assert normalize_table_cell("  a   b  ") == "a b"


def test_normalize_cell_none_and_empty():
    assert normalize_table_cell(None) is None
    assert normalize_table_cell("") == ""
    assert normalize_table_cell("   ") == ""


# --- drifted punctuation in native PyMuPDF cell text -----------------------

from ingestion.extraction.pdf_extractor import _repair_drifted_punctuation  # noqa: E402

_BOX = {"x0": 100.0, "y0": 100.0, "x1": 200.0, "y1": 120.0}


def _word(text, x0, y0=105.0):
    return (x0, y0, x0 + 5.0 * len(text), y0 + 8.0, text, 0, 0, 0)


def test_drifted_decimal_point_is_restored_from_page_words():
    words = [_word("0.71", 110.0)]
    assert _repair_drifted_punctuation("071\n.", _BOX, words) == "0.71"


def test_drifted_commas_minus_and_percent_are_restored():
    words = [_word("400,274", 102.0), _word("(49.86%)", 140.0)]
    assert _repair_drifted_punctuation("400274(4986%)\n, .", _BOX, words) == "400,274 (49.86%)"
    assert _repair_drifted_punctuation("0039\n-.", _BOX, [_word("-0.039", 110.0)]) == "-0.039"


def test_repair_is_skipped_when_characters_differ():
    # Words from the box hold something else: keep the native text.
    assert _repair_drifted_punctuation("071\n.", _BOX, [_word("0.72", 110.0)]) == "071\n."
    # Words outside the cell box are ignored.
    assert _repair_drifted_punctuation("071\n.", _BOX, [_word("0.71", 400.0)]) == "071\n."


def test_cells_without_drift_are_untouched():
    words = [_word("Precision", 110.0)]
    assert _repair_drifted_punctuation("Precision", _BOX, words) == "Precision"
    assert _repair_drifted_punctuation("Results\n-", _BOX, words) == "Results\n-"
    assert _repair_drifted_punctuation(None, _BOX, words) is None
