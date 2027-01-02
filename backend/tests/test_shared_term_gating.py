"""Library search drops papers that do not cover the query: weak papers missing
the topic word every top paper has, and papers under the minimum score."""

from __future__ import annotations

from retrieval.gating import (
    MIN_DOCUMENT_SCORE,
    drop_documents_missing_shared_terms,
    drop_weak_documents,
    shared_query_terms,
)

QUERY = "dysarthria detection using machine learning"


def _doc(title, score, similarity=0.7, abstract="", passage=""):
    return {
        "title": title,
        "abstract": abstract,
        "document_relevance_score": score,
        "similarity_score": similarity,
        "semantic_rank": 1,
        "relevant_passages": [{"blocks": [{"text": passage}]}] if passage else [],
    }


TOP = [
    _doc("Dysarthria detection and speech-to-text transcription using deep learning", 13.3, 0.86),
    _doc("Multilingual dysarthria detection and severity classification", 12.4, 0.82),
    _doc("Digital speech biomarkers of hypokinetic dysarthria", 10.2, 0.81),
    _doc("Cross-lingual dysarthria detection in Parkinson's disease", 8.4, 0.75),
]
COVID = _doc("Deep and machine learning models for COVID-19 and tuberculosis detection", 3.7, 0.68)


def _titles(documents):
    return [document["title"] for document in documents]


def test_only_the_word_every_top_paper_has_is_shared():
    assert shared_query_terms(QUERY, TOP + [COVID]) == ["dysarthria"]


def test_a_weak_paper_missing_the_shared_word_is_dropped():
    assert _titles(drop_documents_missing_shared_terms(QUERY, TOP + [COVID])) == _titles(TOP)


def test_a_strong_paper_missing_the_word_stays():
    differently_worded = _doc("Slurred speech classification with machine learning", 9.0, 0.7)
    kept = drop_documents_missing_shared_terms(QUERY, TOP + [differently_worded])
    assert differently_worded in kept


def test_a_paper_close_in_meaning_stays():
    paraphrase = _doc("Motor speech disorder screening with neural networks", 3.0, 0.75)
    assert paraphrase in drop_documents_missing_shared_terms(QUERY, TOP + [paraphrase])


def test_a_weak_paper_that_mentions_the_word_in_its_passages_stays():
    mentions = _doc("Speech biomarkers review", 3.0, 0.65, passage="Patients with dysarthria were recorded.")
    assert mentions in drop_documents_missing_shared_terms(QUERY, TOP + [mentions])


def test_nothing_is_dropped_without_a_shared_word_or_with_few_papers():
    mixed = [_doc("Speech emotion recognition", 5.0), _doc("Dysarthria therapy", 4.0), COVID]
    assert drop_documents_missing_shared_terms(QUERY, mixed) == mixed
    assert drop_documents_missing_shared_terms(QUERY, [COVID]) == [COVID]


def test_a_topic_the_library_lacks_returns_no_papers():
    closest = [_doc("Machine learning in healthcare communication", 1.5, 0.73),
               _doc("Waste detection in Pomerania", -1.8, 0.71)]
    assert drop_weak_documents(closest) == []


def test_papers_at_or_above_the_minimum_score_and_unscored_papers_stay():
    at_minimum = _doc("Cross-lingual dysarthria classification", MIN_DOCUMENT_SCORE)
    unscored = {"title": "No reranker score"}
    assert drop_weak_documents([*TOP, at_minimum, unscored]) == [*TOP, at_minimum, unscored]
