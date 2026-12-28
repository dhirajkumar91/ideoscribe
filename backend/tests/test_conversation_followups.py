"""The research chat reads follow-up questions in the light of the conversation."""

from __future__ import annotations

import time
from datetime import date

import pytest

from api.routes import search as search_route
from api.schemas.search import SearchRequest, SearchResponse
from conversation.turn_planner import (
    HistoryTurn,
    build_prompt,
    extract_filters,
    extract_paper_refs,
    plan_turn,
)

TODAY = date(2026, 12, 29)
ML = HistoryTurn(
    message="machine learning",
    searched_for="machine learning",
    titles=["Machine learning and deep learning", "A Review on Machine Learning in Healthcare"],
)


def _no_model(prompt):  # pragma: no cover - fails the test if called
    raise AssertionError("the model should not be asked")


# ------------------------------------------------------------------ rules

@pytest.mark.parametrize("message", ["hi", "Hello!", "thanks", "what can you do?"])
def test_small_talk_gets_a_reply_without_searching(message):
    plan = plan_turn(message, [ML], ask_model=_no_model, today=TODAY)
    assert plan.kind == "chat" and plan.reply


def test_a_plain_topic_in_a_new_chat_is_searched_as_typed():
    plan = plan_turn("machine learning healthcare", [], ask_model=_no_model, today=TODAY)
    assert (plan.kind, plan.query, plan.method, plan.rewritten) == ("search", "machine learning healthcare", "literal", False)


@pytest.mark.parametrize(
    ("message", "filters"),
    [
        ("only papers after 2020", {"year_from": 2021}),
        ("since 2019", {"year_from": 2019}),
        ("before 2015", {"year_to": 2014}),
        ("between 2018 and 2021", {"year_from": 2018, "year_to": 2021}),
        ("2016-2019 please", {"year_from": 2016, "year_to": 2019}),
        ("from the last 5 years", {"year_from": 2021}),
        ("published in 2021", {"year_from": 2021, "year_to": 2021}),
        ("just arXiv", {"sources": ["arXiv"]}),
        ("only from CORE", {"sources": ["CORE"]}),
    ],
)
def test_a_pure_filter_follow_up_keeps_the_topic(message, filters):
    plan = plan_turn(message, [ML], ask_model=_no_model, today=TODAY)
    assert plan.kind == "search"
    assert plan.query == "machine learning"
    assert plan.filters == filters
    assert plan.follow_up and plan.method == "rules"


def test_filters_add_up_while_refining_the_same_search():
    previous = HistoryTurn("only after 2020", "machine learning", [], {"year_from": 2021})
    plan = plan_turn("just arXiv", [previous], ask_model=_no_model, today=TODAY)
    assert plan.filters == {"year_from": 2021, "sources": ["arXiv"]}


def test_the_word_core_is_not_the_core_source():
    assert extract_filters("the core concepts of transformers") == {}


# ------------------------------------------------------------------ model

def test_the_model_rewrites_a_follow_up_into_a_standalone_query():
    seen = {}

    def model(prompt):
        seen["prompt"] = prompt
        return {"type": "search", "search_query": "machine learning speech disorders", "follow_up": True,
                "year_from": None, "year_to": None, "sources": None}

    plan = plan_turn("what about speech disorders?", [ML], ask_model=model, today=TODAY)
    assert (plan.query, plan.method, plan.follow_up, plan.rewritten) == (
        "machine learning speech disorders", "model", True, True,
    )
    # The model sees the conversation and the papers it can refer to.
    assert "Turn 1 searched for: machine learning" in seen["prompt"]
    assert "#2 A Review on Machine Learning in Healthcare" in seen["prompt"]


def test_years_found_by_the_rules_win_over_the_models_reading():
    model = lambda prompt: {"type": "search", "search_query": "dysarthria detection", "year_from": 2019, "sources": ["nature"]}  # noqa: E731
    plan = plan_turn("dysarthria detection after 2022, ideally recent", [ML], ask_model=model, today=TODAY)
    assert plan.filters == {"year_from": 2023}  # unknown source dropped, rule year kept


@pytest.mark.parametrize(
    "answer",
    [None, {}, {"type": "search", "search_query": ""}, {"type": "search", "search_query": "x" * 400}, ["not", "a", "dict"]],
)
def test_a_bad_model_answer_falls_back_to_the_users_words(answer):
    plan = plan_turn("can you find me papers about dysarthria detection?", [], ask_model=lambda p: answer, today=TODAY)
    assert (plan.kind, plan.query, plan.method) == ("search", "dysarthria detection", "fallback")


def test_a_failing_model_falls_back_and_keeps_the_topic_for_what_about():
    def broken(prompt):
        raise RuntimeError("provider down")

    plan = plan_turn("what about speech disorders?", [ML], ask_model=broken, today=TODAY)
    assert (plan.query, plan.method, plan.follow_up) == ("machine learning speech disorders", "fallback", True)


def test_a_slow_model_is_not_waited_for():
    def slow(prompt):
        time.sleep(2)
        return {"type": "search", "search_query": "too late"}

    started = time.monotonic()
    plan = plan_turn("how do these methods handle noisy audio?", [ML], ask_model=slow, timeout=0.2, today=TODAY)
    assert time.monotonic() - started < 1.5
    assert plan.method == "fallback"


def test_without_the_model_only_rules_are_used():
    # "these methods" points at the papers on screen; a new subject is a search.
    plan = plan_turn("how do these methods handle noisy audio?", [ML], allow_model=False, ask_model=_no_model, today=TODAY)
    assert (plan.method, plan.kind, plan.papers) == ("fallback", "papers", [])
    plan = plan_turn("graph neural networks for chemistry", [ML], allow_model=False, ask_model=_no_model, today=TODAY)
    assert (plan.method, plan.kind) == ("fallback", "search")


def test_the_prompt_names_the_current_year():
    assert "The current year is 2026" in build_prompt("hi", [], today=TODAY)


# ------------------------------------------------------------------ endpoint

def _paper(doc_id, year, source):
    return {"document_id": doc_id, "title": f"Paper {doc_id}", "published_date": f"{year}-05-01",
            "source_name": source, "relevant_figures": []}


@pytest.fixture
def library(monkeypatch):
    """A stub library: records what was searched and returns four papers."""
    calls = []

    def run_search(request):
        calls.append(request)
        papers = [_paper("a", 2019, "arXiv"), _paper("b", 2022, "OpenAlex"), _paper("c", 2023, "arXiv"),
                  _paper("d", None, "arXiv")]
        return {"query": request.query, "total_results": 4, "results": papers, "total_tables": 2,
                "relevant_tables": [{"table_id": "t1", "document_id": "a"}, {"table_id": "t2", "document_id": "c"}],
                "total_figures": 0}

    monkeypatch.setattr(search_route, "_run_search", run_search)
    monkeypatch.setattr(search_route, "daily_ai_limit_reached", lambda: False)
    monkeypatch.setattr(search_route, "count_entries", lambda owner, session: 1)
    monkeypatch.setattr(search_route, "append_search_entry", lambda owner, session, query, snap: ("e2", 2))
    monkeypatch.setattr(
        search_route,
        "recent_turns",
        lambda owner, session, limit: [{"message": "machine learning", "searched_for": "machine learning",
                                        "filters": {}, "titles": ["Paper a"]}],
    )
    return calls


def test_a_follow_up_in_a_saved_chat_searches_the_topic_with_filters(library):
    payload = search_route.search_endpoint(
        SearchRequest(query="only arXiv papers after 2020", session_id="s1"), client_id="owner-1",
    )
    assert library[0].query == "machine learning"
    assert library[0].limit == 30  # more candidates, because filtering removes some
    assert [p["document_id"] for p in payload["results"]] == ["c"]
    assert [t["table_id"] for t in payload["relevant_tables"]] == ["t2"]
    assert payload["interpretation"]["filters"] == {"year_from": 2021, "sources": ["arXiv"]}
    assert payload["interpretation"]["follow_up"] is True
    assert payload["entry_id"] == "e2"
    # The API's response model keeps the interpretation (the stub papers are not full results).
    validated = SearchResponse.model_validate({**payload, "results": [], "relevant_tables": []})
    assert validated.interpretation.filters.sources == ["arXiv"]


def test_literal_searches_the_exact_words(library):
    payload = search_route.search_endpoint(
        SearchRequest(query="only arXiv papers after 2020", session_id="s1", literal=True), client_id="owner-1",
    )
    assert library[0].query == "only arXiv papers after 2020"
    assert payload["interpretation"]["method"] == "literal"
    assert len(payload["results"]) == 4


def test_a_greeting_is_answered_without_searching_or_saving(library, monkeypatch):
    monkeypatch.setattr(search_route, "append_search_entry", _no_model)
    payload = search_route.search_endpoint(SearchRequest(query="hi", session_id="s1"), client_id="owner-1")
    assert library == []
    assert payload["reply"] and payload["results"] == []
    SearchResponse.model_validate(payload)


def test_guests_get_rules_but_never_the_model(library, monkeypatch):
    monkeypatch.setattr("conversation.turn_planner._default_ask_model", _no_model)
    payload = search_route.search_endpoint(SearchRequest(query="can you find papers about speech therapy?"), client_id=None)
    assert library[0].query == "speech therapy"
    assert payload["interpretation"]["method"] == "fallback"


# ------------------------------------------------------------------ papers already shown

SHOWN = HistoryTurn(
    message="graph neural networks",
    searched_for="graph neural networks",
    titles=[f"GNN paper {n}" for n in range(1, 7)],
    id="e1",
)


@pytest.mark.parametrize("message, refs", [
    ("compare #1 and #3", [1, 3]),
    ("what does paper 2 propose?", [2]),
    ("summarise papers 2, 4 and 5", [2, 4, 5]),
    ("what does the second paper propose?", [2]),
    ("what does the last paper conclude?", [6]),
    ("compare #1 and #9", [1]),  # only cards that were shown
    ("first, what is machine learning?", []),  # an ordinal without a paper is not a reference
])
def test_papers_are_referred_to_by_their_card_numbers(message, refs):
    assert extract_paper_refs(message, list(range(1, 7))) == refs


def test_without_the_model_a_question_about_named_papers_stays_on_them():
    plan = plan_turn("compare #1 and #3", [SHOWN], allow_model=False, today=TODAY)
    assert (plan.kind, plan.papers) == ("papers", [1, 3])
    assert plan.query == "graph neural networks"  # too few words left: match passages to the topic


def test_without_the_model_which_of_these_is_about_all_the_shown_papers():
    plan = plan_turn("which of these use attention?", [SHOWN], allow_model=False, today=TODAY)
    assert (plan.kind, plan.papers) == ("papers", [])


def test_a_new_topic_is_still_searched():
    plan = plan_turn("reinforcement learning for robotics", [SHOWN], allow_model=False, today=TODAY)
    assert plan.kind == "search"


def test_the_model_does_not_preselect_papers_for_which_of_these():
    def model(prompt):
        return {"type": "papers", "search_query": "attention", "paper_numbers": [5], "follow_up": True}

    plan = plan_turn("which of these use attention?", [SHOWN], ask_model=model, today=TODAY)
    assert (plan.kind, plan.papers) == ("papers", [])


def test_the_model_picks_the_paper_a_description_names():
    def model(prompt):
        return {"type": "papers", "search_query": "healthcare applications", "paper_numbers": [5, 99], "follow_up": True}

    plan = plan_turn("what does the healthcare one say?", [SHOWN], ask_model=model, today=TODAY)
    assert (plan.kind, plan.papers) == ("papers", [5])


def test_named_papers_win_over_a_model_that_wants_to_search():
    def model(prompt):
        return {"type": "search", "search_query": "comparison of gnn models", "follow_up": True}

    plan = plan_turn("compare #2 and #4", [SHOWN], ask_model=model, today=TODAY)
    assert (plan.kind, plan.papers) == ("papers", [2, 4])


def test_a_comparison_with_no_subject_matches_passages_to_the_topic():
    def model(prompt):
        return {"type": "papers", "search_query": "compare paper 1 and paper 3", "paper_numbers": [1, 3]}

    plan = plan_turn("compare #1 and #3", [SHOWN], ask_model=model, today=TODAY)
    assert (plan.query, plan.papers) == ("graph neural networks", [1, 3])


def _shown_paper(doc_id, card_number=None):
    paper = {"document_id": doc_id, "title": f"Paper {doc_id}", "published_date": "2022-01-01",
             "source_name": "arXiv", "relevant_figures": [],
             "relevant_passages": [{"content": f"old passage {doc_id}"}]}
    if card_number is not None:
        paper["card_number"] = card_number
    return paper


@pytest.fixture
def shown_chat(library, monkeypatch):
    """The previous answer showed papers a, b, c, d as #1-#4."""
    previous = {"id": "e1", "message": "graph neural networks", "searched_for": "graph neural networks",
                "filters": {}, "titles": ["Paper a", "Paper b", "Paper c", "Paper d"], "numbers": [1, 2, 3, 4]}
    monkeypatch.setattr(search_route, "recent_turns", lambda owner, session, limit: [previous])
    snapshot = {"results": [_shown_paper(d) for d in "abcd"],
                "relevant_tables": [{"table_id": "t1", "document_id": "a"}, {"table_id": "t3", "document_id": "c"}]}
    entries = {"e1": {"id": "e1", "session_id": "s1", "query": "graph neural networks", "snapshot": snapshot}}
    monkeypatch.setattr(search_route, "get_entry",
                        lambda owner, entry_id: entries.get(entry_id) if owner == "owner-1" else None)
    focused = []

    def passages(question, ids):
        focused.append((question, ids))
        return {"c": [{"content": f"new passage about {question}"}]}

    monkeypatch.setattr(search_route, "passages_within_documents", passages)
    monkeypatch.setattr("conversation.turn_planner._default_ask_model", lambda prompt: None)
    return {"library": library, "entries": entries, "focused": focused}


def test_a_question_about_shown_papers_reuses_them_without_searching(shown_chat):
    payload = search_route.search_endpoint(SearchRequest(query="compare #1 and #3", session_id="s1"), client_id="owner-1")
    assert shown_chat["library"] == []
    assert [(p["document_id"], p["card_number"]) for p in payload["results"]] == [("a", 1), ("c", 3)]
    assert shown_chat["focused"] == [("graph neural networks", ["a", "c"])]
    # Fresh passages where found, the ones shown before otherwise.
    assert payload["results"][1]["relevant_passages"][0]["content"] == "new passage about graph neural networks"
    assert payload["results"][0]["relevant_passages"][0]["content"] == "old passage a"
    assert [t["table_id"] for t in payload["relevant_tables"]] == ["t1", "t3"]
    assert payload["interpretation"]["kind"] == "papers"
    assert payload["interpretation"]["papers"] == [1, 3]
    assert payload["interpretation"]["based_on_entry_id"] == "e1"
    validated = SearchResponse.model_validate({**payload, "results": [], "relevant_tables": []})
    assert validated.interpretation.based_on_entry_id == "e1"


def test_cards_keep_the_numbers_they_were_shown_with(shown_chat):
    # The previous turn was itself about papers #2 and #4.
    shown_chat["entries"]["e1"]["snapshot"]["results"] = [_shown_paper("b", 2), _shown_paper("d", 4)]
    payload = search_route.search_endpoint(SearchRequest(query="which of these is newer?", session_id="s1"),
                                           client_id="owner-1")
    assert [(p["document_id"], p["card_number"]) for p in payload["results"]] == [("b", 2), ("d", 4)]


def test_if_the_earlier_papers_are_gone_the_question_is_searched(shown_chat):
    shown_chat["entries"].clear()
    payload = search_route.search_endpoint(SearchRequest(query="compare #1 and #3", session_id="s1"), client_id="owner-1")
    assert len(shown_chat["library"]) == 1
    assert payload["interpretation"]["kind"] == "search"


def test_a_failed_passage_lookup_keeps_the_earlier_passages(shown_chat, monkeypatch):
    def broken(question, ids):
        raise RuntimeError("database down")

    monkeypatch.setattr(search_route, "passages_within_documents", broken)
    payload = search_route.search_endpoint(SearchRequest(query="compare #1 and #3", session_id="s1"), client_id="owner-1")
    assert [p["relevant_passages"][0]["content"] for p in payload["results"]] == ["old passage a", "old passage c"]


def test_years_the_model_repeats_in_the_query_are_left_to_the_filter():
    def model(prompt):
        return {"type": "search", "search_query": "audio transformers 2021 onward", "follow_up": False,
                "year_from": 2021, "year_to": None, "sources": None}

    plan = plan_turn("transformers for audio since 2021", [], ask_model=model, today=TODAY)
    assert (plan.query, plan.filters) == ("audio transformers", {"year_from": 2021})


def test_asking_for_more_papers_like_a_shown_one_is_a_new_search():
    def model(prompt):
        return {"type": "papers", "search_query": "equivariant gnns", "paper_numbers": [3], "follow_up": True}

    plan = plan_turn("find more papers like the third one", [SHOWN], ask_model=model, today=TODAY)
    assert (plan.kind, plan.query) == ("search", "equivariant gnns")
    plan = plan_turn("find more papers like the third one", [SHOWN], allow_model=False, today=TODAY)
    assert (plan.kind, plan.query) == ("search", "GNN paper 3")


def test_a_research_question_is_never_taken_as_small_talk():
    def model(prompt):
        return {"type": "chat", "reply": "Machine learning is a field of AI."}

    plan = plan_turn("first, what is machine learning?", [SHOWN], ask_model=model, today=TODAY)
    assert plan.kind == "search" and "machine learning" in plan.query
    plan = plan_turn("who made you?", [SHOWN], ask_model=model, today=TODAY)
    assert plan.kind == "chat"
