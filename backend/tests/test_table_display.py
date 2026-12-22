"""Display grid for search-result tables (search/table_display.py)."""

from retrieval.table_display import build_table_display, clean_cell


def test_first_row_header_is_promoted():
    display = build_table_display({
        "column_headers": None,
        "table_data": [
            ["Class", "Precision", "Recall"],
            ["Fake", "0.91", "0.88"],
            ["Real", "0.87", "0.90"],
        ],
    })
    assert display["header_source"] == "first_row"
    assert display["columns"] == ["Class", "Precision", "Recall"]
    assert display["rows"] == [["Fake", "0.91", "0.88"], ["Real", "0.87", "0.90"]]
    assert display["numeric_columns"] == [False, True, True]


def test_stored_headers_win():
    display = build_table_display({
        "column_headers": ["A", "B"],
        "table_data": [["1", "2"]],
    })
    assert display["header_source"] == "extracted"
    assert display["columns"] == ["A", "B"]
    assert display["rows"] == [["1", "2"]]


def test_key_value_and_numeric_first_rows_are_not_headers():
    key_value = build_table_display({"table_data": [
        ["DOME", "Version", "1.0"],
        ["Data", "Provenance", "Protein Data Bank structures."],
    ]})
    assert key_value["header_source"] == "none"
    assert key_value["columns"] == []
    assert len(key_value["rows"]) == 2

    prose = build_table_display({"table_data": [
        ["Question", "There exist real numbers x and y, both greater than 1, such that the logs are equal. Find xy."],
        ["Baseline", "Response text."],
    ]})
    assert prose["header_source"] == "none"


def test_year_labels_can_be_headers():
    display = build_table_display({"table_data": [
        ["Firm", "2023", "2025"],
        ["Acme", "12.5", "20.1"],
    ]})
    assert display["columns"] == ["Firm", "2023", "2025"]


def test_grouped_two_row_header_is_merged():
    display = build_table_display({"table_data": [
        ["Model", "Quantiles", None, None],
        [None, "t=25th", "t=50th", "t=75th"],
        ["DSM", "0.66", "0.67", "0.70"],
    ]})
    assert display["columns"] == [
        "Model", "Quantiles · t=25th", "Quantiles · t=50th", "Quantiles · t=75th",
    ]
    assert display["rows"] == [["DSM", "0.66", "0.67", "0.70"]]


def test_group_labels_span_their_columns_only():
    display = build_table_display({"table_data": [
        ["Feature", "Classifier", "UA-Speech", "", "TORGO", ""],
        ["", "", "ACC", "SP", "ACC", "SP"],
        ["wav2vec2", "SVM", "99.1", "98.0", "95.2", "91.0"],
    ]})
    assert display["columns"] == [
        "Feature", "Classifier", "UA-Speech · ACC", "UA-Speech · SP", "TORGO · ACC", "TORGO · SP",
    ]


def test_unit_row_attaches_to_header():
    display = build_table_display({"table_data": [
        ["Model", "Params", "Experts"],
        ["", "(B)", "(N)"],
        ["OLMoE", "7.0", "64"],
    ]})
    assert display["columns"] == ["Model", "Params (B)", "Experts (N)"]


def test_section_divider_row_is_not_a_subheader():
    display = build_table_display({"table_data": [
        ["Reference", "Use case", "Model"],
        ["", "", "FEDERATED LEARNING"],
        ["Dou et al.", "CT analysis", "RetinaNet"],
    ]})
    assert display["columns"] == ["Reference", "Use case", "Model"]
    assert display["rows"][0] == ["", "", "FEDERATED LEARNING"]


def test_ragged_rows_are_padded_and_empty_rows_columns_dropped():
    display = build_table_display({"table_data": [
        ["Name", "Value", ""],
        ["a", "1"],
        ["", "", ""],
        ["b", "2", "", ""],
    ]})
    assert display["columns"] == ["Name", "Value"]
    assert display["rows"] == [["a", "1"], ["b", "2"]]


def test_repeated_header_row_is_dropped():
    display = build_table_display({"table_data": [
        ["Model", "F1"],
        ["SVM", "0.7"],
        ["Model", "F1"],
        ["CNN", "0.8"],
    ]})
    assert display["rows"] == [["SVM", "0.7"], ["CNN", "0.8"]]


def test_merged_numbers_split_into_following_empty_cells():
    display = build_table_display({"table_data": [
        ["State", "Confirmed", "Increase"],
        ["Kerala", "3588 2601", ""],
    ]})
    assert display["rows"] == [["Kerala", "3588", "2601"]]


def test_merged_numbers_kept_when_counts_do_not_match():
    display = build_table_display({"table_data": [
        ["State", "Confirmed", "Increase"],
        ["Kerala", "3588 2601 12", ""],
    ]})
    assert display["rows"] == [["Kerala", "3588 2601 12", ""]]


def test_clean_cell():
    assert clean_cell("N​pos​ = 44") == "Npos = 44"
    assert clean_cell("Results ........ 12") == "Results 12"
    assert clean_cell("purpose- specific") == "purpose-specific"
    assert clean_cell("Response [...] end") == "Response [...] end"
    assert clean_cell("range 0..5") == "range 0..5"
    assert clean_cell("line one\nline two") == "line one line two"
    assert clean_cell(None) == ""
    assert clean_cell(0.5) == "0.5"
