"""Discovery corrects misspelled topics and keeps off-topic papers out."""

from __future__ import annotations

import pytest

from api.routes import discovery as discovery_route
from api.schemas.discovery import DiscoveryRequest, DiscoveryResponse
from discovery import spelling
from discovery.relevance import missing_query_terms, rank_and_filter_papers, rarity_anchor_terms


def _paper(title, abstract=""):
    return {"title": title, "abstract": abstract, "authors": [], "sources": ["arxiv"]}


# ------------------------------------------------------------------ spelling

@pytest.mark.parametrize(("typed", "corrected", "accepted"), [
    ("dyserthria detection", "dysarthria detection", True),
    ("machine lerning", "machine learning", True),
    ("alzhimers speech", "Alzheimer's speech", True),
    ("dysarthria detection", "speech disorder detection", False),       # a different topic
    ("dyserthria detection", "dysarthria detection in children", False),  # words added
    ("cnn audio", "can audio", False),                                   # short words are left alone
    ("lstm 2020", "lstm 2021", False),                                   # numbers are left alone
    ("BERT models", "Bert models", False),                               # only case: nothing to fix
])
def test_only_spelling_changes_count_as_a_fix(typed, corrected, accepted):
    assert spelling.is_spelling_fix(typed, corrected) is accepted


WORKS = {"dyserthria detection": 0, "dysarthria detection": 22422, "dyserythria detection": 0,
         "speech emotion recognition": 9000, "speech emotional recognition": 300}


def _suggest(known=(), fixes=None, unknown=()):
    fixes = fixes or {}

    def suggest(word):
        if word in fixes:
            return fixes[word]
        if word in unknown:
            return spelling.UNKNOWN
        return spelling.KNOWN
    return suggest


def _no_model(prompt):  # pragma: no cover - fails the test if called
    raise AssertionError("the model should not be asked")


def test_a_misspelled_word_is_corrected_when_the_literature_agrees():
    corrected = spelling.correct_spelling(
        "dyserthria detection", suggest=_suggest(fixes={"dyserthria": "dysarthria"}),
        ask=_no_model, count=WORKS.get,
    )
    assert corrected == "dysarthria detection"


def test_a_correctly_spelled_topic_costs_no_model_call():
    assert spelling.correct_spelling("speech emotion recognition", suggest=_suggest(),
                                     ask=_no_model, count=WORKS.get) is None


def test_the_models_wrong_suggestion_is_rejected_by_the_counts():
    # The dictionary does not know the word; the model guesses a spelling no paper uses.
    corrected = spelling.correct_spelling(
        "dyserthria detection", suggest=_suggest(unknown={"dyserthria"}),
        ask=lambda prompt: {"candidates": ["dyserythria detection", "dysarthria detection"]},
        count=WORKS.get,
    )
    assert corrected == "dysarthria detection"
    corrected = spelling.correct_spelling(
        "dyserthria detection", suggest=_suggest(unknown={"dyserthria"}),
        ask=lambda prompt: {"candidates": ["dyserythria detection"]}, count=WORKS.get,
    )
    assert corrected is None


def test_a_suggestion_the_literature_uses_less_is_not_taken():
    corrected = spelling.correct_spelling(
        "speech emotion recognition", suggest=_suggest(fixes={"emotion": "emotional"}),
        ask=_no_model, count=WORKS.get,
    )
    assert corrected is None


def test_without_openalex_the_topic_is_kept_as_typed():
    corrected = spelling.correct_spelling(
        "dyserthria detection", suggest=_suggest(fixes={"dyserthria": "dysarthria"}),
        ask=_no_model, count=lambda topic: None,
    )
    assert corrected is None


def test_capitals_are_kept_when_correcting():
    corrected, ask_model = spelling.dictionary_candidate(
        "Dyserthria Detection", suggest=_suggest(fixes={"Dyserthria": "dysarthria"}),
    )
    assert (corrected, ask_model) == ("Dysarthria Detection", False)


# ------------------------------------------------------------------ relevance

GENERIC = [_paper("Detecting Botnets Through Log Correlation"), _paper("Waste detection in Pomerania"),
           _paper("Oriented object detection survey"), _paper("Trash Detection on Water Channels")]


def test_a_word_no_paper_mentions_is_reported():
    assert missing_query_terms(GENERIC, "dyserthria detection") == ["dyserthria"]
    assert missing_query_terms(GENERIC, "object detection") == []


def test_rare_terms_become_anchors_only_next_to_common_ones():
    assert rarity_anchor_terms({"parkinson": 2, "detection": 9}, 10) == {"parkinson"}
    assert rarity_anchor_terms({"speech": 9, "emotion": 8}, 10) == set()   # nothing to tell apart
    assert rarity_anchor_terms({"parkinson": 0, "detection": 9}, 10) == set()


def test_papers_matching_only_the_generic_word_drop_out_for_any_topic():
    relevant = [_paper("Parkinson's disease detection from voice"), _paper("Early Parkinson detection with gait")]
    ranked = rank_and_filter_papers(relevant + GENERIC * 3, "parkinson detection")
    titles = [paper["title"] for paper in ranked]
    assert set(titles[:2]) == {paper["title"] for paper in relevant}
    # Off-topic papers only fill up to the backfill minimum, after the relevant ones.
    assert len(ranked) <= 10


def test_papers_matching_a_small_part_of_the_topic_drop_out_when_enough_match_more():
    full = [_paper(f"Graph neural networks for drug discovery, part {n}") for n in range(10)]
    partial = [_paper("Towards dropout training for convolutional neural networks"),
               _paper("LLM agents for drug discovery")]
    ranked = rank_and_filter_papers(partial + full, "graph neural networks for drug discovery")
    assert [paper["title"] for paper in ranked] == [paper["title"] for paper in full]


def test_one_word_matches_stay_when_few_papers_match_more():
    full = [_paper("Dysarthria detection using machine learning")]
    partial = [_paper("Oro-motor exercises in dysarthria management")]
    ranked = rank_and_filter_papers(partial + full, "dysarthria detection using machine learning")
    assert [paper["title"] for paper in ranked] == [full[0]["title"], partial[0]["title"]]


# ------------------------------------------------------------------ endpoint

@pytest.fixture
def sources(monkeypatch):
    searched = []

    def search(topic, max_results):
        searched.append(topic)
        papers = GENERIC if "dyserthria" in topic else [_paper("Dysarthria detection with CNNs")] + GENERIC
        return {"papers": papers, "errors": {}}

    monkeypatch.setattr(discovery_route.orchestrator, "search", search)
    return searched


def test_the_endpoint_searches_the_corrected_topic_and_says_so(sources, monkeypatch):
    monkeypatch.setattr(discovery_route, "correct_spelling", lambda topic: "dysarthria detection")
    payload = discovery_route.discovery_endpoint(DiscoveryRequest(query="dyserthria detection"))
    assert sources == ["dysarthria detection"]
    assert (payload["query"], payload["corrected_from"], payload["missing_terms"]) == (
        "dysarthria detection", "dyserthria detection", [],
    )
    assert payload["results"][0]["title"] == "Dysarthria detection with CNNs"
    assert DiscoveryResponse.model_validate(payload).corrected_from == "dyserthria detection"


def test_exact_searches_as_typed_and_reports_the_missing_word(sources, monkeypatch):
    monkeypatch.setattr(discovery_route, "correct_spelling", _no_model)
    payload = discovery_route.discovery_endpoint(DiscoveryRequest(query="dyserthria detection", exact=True))
    assert sources == ["dyserthria detection"]
    assert (payload["corrected_from"], payload["missing_terms"]) == (None, ["dyserthria"])
