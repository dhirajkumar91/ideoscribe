from database.research_session_repository import (
    MAX_TITLE_CHARS,
    _base_title,
    _with_suffix,
)


def test_base_title_strips_only_a_trailing_number_suffix():
    assert _base_title("Machine Learning (2)") == "Machine Learning"
    assert _base_title("Machine  Learning   (12)") == "Machine Learning"
    assert _base_title("COVID (19) Impact") == "COVID (19) Impact"
    assert _base_title("Plain title") == "Plain title"


def test_with_suffix_numbers_from_two_and_respects_length_limit():
    assert _with_suffix("Topic", 1) == "Topic"
    assert _with_suffix("Topic", 2) == "Topic (2)"
    long_title = "x" * MAX_TITLE_CHARS
    numbered = _with_suffix(long_title, 13)
    assert numbered.endswith(" (13)")
    assert len(numbered) == MAX_TITLE_CHARS
