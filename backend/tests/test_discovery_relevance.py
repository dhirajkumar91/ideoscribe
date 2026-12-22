from pydantic import ValidationError

from api.schemas.discovery import DiscoveryRequest
from discovery.relevance import (
    BACKFILL_MINIMUM_COUNT,
    clean_abstract,
    clean_paper_metadata,
    compute_paper_relevance,
    compute_relevance_score,
    deduplicate_authors,
    extract_query_terms,
    is_clear_outlier,
    rank_and_filter_papers,
)
from discovery.deduplication import deduplicate_papers
from discovery.orchestrator import (
    DEFAULT_MAX_RESULTS_PER_SOURCE,
    MAX_RESULTS_PER_SOURCE,
    SearchOrchestrator,
    effective_per_source_limit,
)


QUERY = "machine learning healthcare"


def _paper(title, abstract, sources=None, authors=None, **extra):
    paper = {
        "title": title,
        "abstract": abstract,
        "authors": authors or [],
        "sources": sources or ["crossref"],
        "pdf_url": None,
    }
    paper.update(extra)
    return paper


# --- Cleanup: stray HTML fragments in abstracts -------------------------


def test_clean_abstract_removes_stray_p_and_jats_fragments():
    cleaned = clean_abstract(
        "<jats:p>Machine learning helps clinicians.</jats:p> "
        "</p> It improves diagnosis."
    )
    assert cleaned == "Machine learning helps clinicians. It improves diagnosis."
    assert "</p>" not in cleaned
    assert "jats" not in cleaned


def test_clean_abstract_handles_entities_incomplete_fragments_and_none():
    assert clean_abstract(None) is None
    assert clean_abstract("") is None
    assert clean_abstract("Fish &lt;/jats:p&gt; chips") == "Fish chips"
    assert clean_abstract("Result </p") == "Result"
    # Ordinary comparison text is not HTML and must survive.
    assert clean_abstract("Effect was significant, p < 0.05.") == (
        "Effect was significant, p < 0.05."
    )


def test_clean_abstract_collapses_whitespace():
    assert clean_abstract("  Machine   learning\n healthcare  ") == (
        "Machine learning healthcare"
    )


# --- Cleanup: author deduplication --------------------------------------


def test_deduplicate_authors_removes_exact_and_case_duplicates():
    assert deduplicate_authors(
        ["John Smith", "John Smith", "  john   smith ", ""]
    ) == ["John Smith"]


def test_deduplicate_authors_merges_name_variants_keeping_fullest_name():
    # Initial-only, reordered, and middle-initial variants of one person.
    assert deduplicate_authors(
        ["J. Smith", "John Smith", "Smith, John", "John A. Smith"]
    ) == ["John A. Smith"]


def test_deduplicate_authors_keeps_distinct_people_sharing_a_surname():
    assert deduplicate_authors(
        ["John Smith", "Jane Smith", "James Jones", "J. Jones"]
    ) == ["John Smith", "Jane Smith", "James Jones"]


def test_deduplicate_authors_handles_none_and_string_input():
    assert deduplicate_authors(None) == []
    assert deduplicate_authors("Alice Doe") == ["Alice Doe"]


def test_clean_paper_metadata_cleans_abstract_and_authors():
    cleaned = clean_paper_metadata(
        _paper(
            "Machine learning in healthcare",
            "<jats:p>machine learning</jats:p></p> for healthcare",
            authors=["J. Smith", "John Smith", "Jane Doe", "Jane Doe"],
        )
    )
    assert cleaned["abstract"] == "machine learning for healthcare"
    assert cleaned["authors"] == ["John Smith", "Jane Doe"]


# --- Relevance scoring ----------------------------------------------------


def test_extract_query_terms_drops_stopwords_and_generic_framing():
    assert extract_query_terms(
        "machine learning applications in healthcare"
    ) == ["machine", "learning", "healthcare"]


def test_title_overlap_outweighs_abstract_overlap():
    title_match = _paper(
        "Machine learning in healthcare",
        "This paper discusses hospitals.",
    )
    abstract_match = _paper(
        "Hospital administration today",
        "Machine learning healthcare systems are discussed at length.",
    )
    assert compute_relevance_score(title_match, QUERY) > compute_relevance_score(
        abstract_match, QUERY
    )


def test_multi_source_agreement_adds_small_boost():
    single = _paper("Machine learning healthcare", "machine learning")
    multi = _paper(
        "Machine learning healthcare",
        "machine learning",
        sources=["crossref", "openalex", "arxiv"],
    )
    relevance_single = compute_paper_relevance(single, extract_query_terms(QUERY))
    relevance_multi = compute_paper_relevance(multi, extract_query_terms(QUERY))

    assert relevance_multi["score"] > relevance_single["score"]
    assert abs(
        relevance_multi["multi_source_boost"]
        - (relevance_multi["score"] - relevance_single["score"])
    ) < 1e-9
    assert relevance_multi["multi_source_boost"] <= 0.5


def test_zero_overlap_paper_scores_zero_without_sources():
    paper = _paper("Cooking recipes", "Kitchens and gardens")
    assert compute_relevance_score(paper, QUERY) == 0.0


# --- Ranking and outlier filtering ----------------------------------------


def test_rank_and_filter_sorts_by_relevance_descending():
    papers = [
        _paper("Hospital notes", "machine learning healthcare overview"),
        _paper(
            "Machine learning in healthcare",
            "machine learning healthcare diagnosis",
        ),
        _paper("Machine learning basics", "An introduction."),
    ]

    ranked = rank_and_filter_papers(papers, QUERY)

    assert [paper["title"] for paper in ranked] == [
        "Machine learning in healthcare",
        "Machine learning basics",
        "Hospital notes",
    ]


def test_rank_and_filter_drops_zero_overlap_outliers_when_relevant_exist():
    papers = [
        _paper("Cooking recipes for chefs", "Kitchens, gardens, and meals."),
        _paper(
            "Machine learning in healthcare",
            "machine learning improves healthcare diagnosis",
        ),
    ]

    ranked = rank_and_filter_papers(papers, QUERY)

    assert [paper["title"] for paper in ranked] == [
        "Machine learning in healthcare"
    ]


def test_rank_and_filter_drops_trivial_abstract_only_outlier():
    # Long query: a single incidental abstract mention, no title match,
    # from a single source, is a clear off-topic filler result. With at
    # least BACKFILL_MINIMUM_COUNT strict survivors it stays filtered;
    # backfill only rescues matched candidates on scarce queries.
    long_query = "machine learning healthcare diagnosis treatment"
    outlier = _paper(
        "Hospital catering menus",
        "Our learning kitchen serves lunch to staff.",
    )
    relevant = [
        _paper(
            f"Machine learning for healthcare diagnosis {index}",
            "machine learning healthcare diagnosis treatment outcomes",
        )
        for index in range(10)
    ]
    assert is_clear_outlier(outlier, long_query)
    assert not is_clear_outlier(relevant[0], long_query)

    ranked = rank_and_filter_papers([outlier, *relevant], long_query)
    assert [paper["title"] for paper in ranked] == [
        paper["title"] for paper in relevant
    ]


def test_rank_and_filter_fallback_never_returns_empty_for_niche_query():
    # No paper overlaps the query wording (synonym-style niche query);
    # the sorted papers are kept rather than returning zero results.
    papers = [
        _paper("Neural networks for clinics", "Deep models in hospitals."),
        _paper("Statistical models for wards", "Regression in hospitals."),
    ]

    ranked = rank_and_filter_papers(papers, QUERY)

    assert len(ranked) == 2


def test_rank_and_filter_keeps_single_term_abstract_match():
    papers = [
        _paper("Cooking recipes", "Kitchens and gardens."),
        _paper("Hospital administration", "machine systems in hospitals."),
    ]

    ranked = rank_and_filter_papers(papers, "machine")

    assert [paper["title"] for paper in ranked] == ["Hospital administration"]


def test_rank_and_filter_keeps_multi_source_abstract_match():
    multi_source = _paper(
        "Hospital administration today",
        "machine systems are reviewed",
        sources=["crossref", "openalex"],
    )
    relevant = _paper(
        "Machine learning in healthcare",
        "machine learning healthcare",
    )

    # The same single abstract hit from only one source is an outlier;
    # agreement across two sources is what keeps the paper above.
    single_source_twin = _paper(
        multi_source["title"], multi_source["abstract"], sources=["crossref"]
    )
    assert is_clear_outlier(
        single_source_twin, "machine learning healthcare diagnosis treatment"
    )

    ranked = rank_and_filter_papers(
        [multi_source, relevant],
        "machine learning healthcare diagnosis treatment",
    )

    assert {paper["title"] for paper in ranked} == {
        multi_source["title"],
        relevant["title"],
    }


def test_rank_and_filter_empty_input():
    assert rank_and_filter_papers([], QUERY) == []


def test_rank_and_filter_does_not_add_scoring_fields_to_papers():
    ranked = rank_and_filter_papers(
        [_paper("Machine learning healthcare", "machine learning")],
        QUERY,
    )
    assert "_relevance_score" not in ranked[0]
    assert "score" not in ranked[0]
    assert set(ranked[0]) == {"title", "abstract", "authors", "sources", "pdf_url"}


# --- Orchestrator integration ----------------------------------------------


class _StubAdapter:
    def __init__(self, source_name, papers=None, error=None):
        self.source_name = source_name
        self._papers = papers or []
        self._error = error

    def search(self, topic, max_results=10):
        if self._error is not None:
            raise RuntimeError(self._error)
        return [dict(paper) for paper in self._papers]


class _StubRegistry:
    def __init__(self, adapters):
        self._adapters = adapters

    def get_all(self):
        return list(self._adapters)


def test_orchestrator_merges_ranks_cleans_and_reports_source_errors():
    shared = {
        "title": "Machine learning in healthcare",
        "abstract": "<jats:p>machine learning for healthcare</jats:p></p>",
        "authors": ["J. Smith"],
        "doi": "10.1234/shared",
        "published_date": None,
        "source_url": "https://example.org/shared",
        "pdf_url": "https://example.org/shared.pdf",
        "external_id": "shared-1",
    }
    same_from_other_source = dict(
        shared,
        authors=["John Smith", "Jane Doe"],
        pdf_url=None,
    )
    orchestrator = SearchOrchestrator.__new__(SearchOrchestrator)
    orchestrator.registry = _StubRegistry(
        [
            _StubAdapter("crossref", [shared]),
            _StubAdapter("openalex", [same_from_other_source]),
            _StubAdapter(
                "core",
                [
                    _paper(
                        "Cooking recipes",
                        "Kitchens and gardens.",
                        sources=["core"],
                    )
                ],
            ),
            _StubAdapter("semantic_scholar", error="429 Too Many Requests"),
        ]
    )

    result = orchestrator.search(QUERY, max_results=5)

    assert result["errors"] == {"semantic_scholar": "429 Too Many Requests"}
    assert [paper["title"] for paper in result["papers"]] == [
        "Machine learning in healthcare"
    ]
    merged = result["papers"][0]
    assert merged["abstract"] == "machine learning for healthcare"
    assert merged["authors"] == ["John Smith", "Jane Doe"]
    assert set(merged["sources"]) == {"crossref", "openalex"}
    assert merged["pdf_url"] == "https://example.org/shared.pdf"


# --- Domain-term weighting, anchors, and tiered backfill --------------------

DYSARTHRIA_QUERY = "multilingual dysarthria severity detection"


def test_domain_terms_outweigh_generic_task_terms():
    on_domain = _paper(
        "Multilingual dysarthria severity detection",
        "Speech severity assessment in dysarthria.",
    )
    generic_task = _paper(
        "Multilingual text classification and detection",
        "multilingual classification detection models",
    )

    assert compute_relevance_score(on_domain, DYSARTHRIA_QUERY) > (
        compute_relevance_score(generic_task, DYSARTHRIA_QUERY)
    )


def test_paper_missing_domain_anchor_is_strict_outlier():
    # Matches multilingual + detection/classification-style generic
    # task terms but never mentions dysarthria: off-domain for the
    # query even though raw overlap is non-trivial.
    nlp_paper = _paper(
        "Multilingual syntax parsing and text classification",
        "multilingual detection of syntactic structures in text",
    )
    on_domain = _paper(
        "Dysarthria severity detection in multilingual speech",
        "dysarthria severity multilingual",
    )

    assert is_clear_outlier(nlp_paper, DYSARTHRIA_QUERY)
    assert not is_clear_outlier(on_domain, DYSARTHRIA_QUERY)


def test_acoustic_scene_paper_missing_anchor_is_filtered_when_pool_is_rich():
    on_domain = [
        _paper(
            f"Multilingual dysarthria severity detection study {index}",
            "multilingual dysarthria severity detection speech",
            sources=["openalex"],
        )
        for index in range(BACKFILL_MINIMUM_COUNT + 2)
    ]
    nlp_paper = _paper(
        "Multilingual syntax and named entity recognition",
        "multilingual classification detection syntax entities",
        sources=["arxiv"],
    )
    acoustic_scene = _paper(
        "Acoustic scene classification for urban environments",
        "detection classification of acoustic scenes severity",
        sources=["core"],
    )

    ranked = rank_and_filter_papers(
        [nlp_paper, acoustic_scene, *on_domain],
        DYSARTHRIA_QUERY,
    )

    assert [paper["title"] for paper in ranked] == [
        paper["title"] for paper in on_domain
    ]


def test_tiered_backfill_populates_scarce_niche_query():
    # Only two strict survivors: matched-but-off-anchor candidates
    # backfill (score-ordered) instead of leaving the query near-empty,
    # while a zero-overlap paper still stays out.
    strict = [
        _paper(
            "Multilingual dysarthria severity detection",
            "dysarthria severity speech",
        ),
        _paper(
            "Dysarthria detection in multilingual speakers",
            "multilingual dysarthria detection",
        ),
    ]
    backfill = [
        _paper(
            "Hospital catering menus",
            "Our learning kitchen serves lunch.",
        ),
        _paper(
            "Multilingual text classification",
            "multilingual classification detection",
        ),
    ]
    zero_overlap = _paper("Cooking recipes", "Kitchens and gardens.")

    ranked = rank_and_filter_papers(
        [*backfill, zero_overlap, *strict],
        DYSARTHRIA_QUERY,
    )

    titles = [paper["title"] for paper in ranked]
    # Strict tier first, then the matched backfill candidate.
    assert titles[:2] == [paper["title"] for paper in strict]
    assert "Multilingual text classification" in titles
    assert "Cooking recipes" not in titles
    assert len(ranked) >= len(strict)


def test_consecutive_phrase_match_beats_scattered_terms():
    phrase = _paper(
        "Machine learning healthcare review",
        "unrelated background text here",
    )
    scattered = _paper(
        "Healthcare and machine based learning review",
        "unrelated background text here",
    )

    assert compute_relevance_score(phrase, QUERY) > compute_relevance_score(
        scattered, QUERY
    )


def test_cross_lingual_synonym_matches_multilingual_paper():
    paper = _paper(
        "Multilingual dysarthria detection",
        "multilingual speech assessment",
    )
    relevance = compute_paper_relevance(
        paper,
        extract_query_terms("cross-lingual dysarthria detection"),
    )
    assert "lingual" in relevance["matched_terms"]
    assert "dysarthria" in relevance["anchor_hits"]


# --- Result volume ------------------------------------------------------------


def test_discovery_request_defaults_to_richer_per_source_pool():
    request = DiscoveryRequest(query="machine learning healthcare")

    assert request.max_results_per_source == DEFAULT_MAX_RESULTS_PER_SOURCE == 10
    assert (
        DiscoveryRequest(
            query="machine learning healthcare",
            max_results_per_source=25,
        ).max_results_per_source
        == 25
    )

    try:
        DiscoveryRequest(
            query="machine learning healthcare",
            max_results_per_source=26,
        )
        raise AssertionError("expected ValidationError above the cap")
    except ValidationError:
        pass


def test_effective_per_source_limit_respects_ui_and_clamps():
    assert effective_per_source_limit(None) == 10
    assert effective_per_source_limit(5) == 5
    assert effective_per_source_limit(3) == 3
    assert effective_per_source_limit(100) == MAX_RESULTS_PER_SOURCE == 25
    assert effective_per_source_limit(0) == 10
    assert effective_per_source_limit("bad") == 10


class _RecordingAdapter(_StubAdapter):
    def __init__(self, source_name, papers=None, error=None):
        super().__init__(source_name, papers=papers, error=error)
        self.requested_limits = []

    def search(self, topic, max_results=10):
        self.requested_limits.append(max_results)
        return super().search(topic, max_results=max_results)


def test_orchestrator_fetch_limit_defaults_and_respects_selection():
    default_adapter = _RecordingAdapter("openalex")
    orchestrator = SearchOrchestrator.__new__(SearchOrchestrator)
    orchestrator.registry = _StubRegistry([default_adapter])

    orchestrator.search(QUERY)
    orchestrator.search(QUERY, max_results=5)
    orchestrator.search(QUERY, max_results=100)

    assert default_adapter.requested_limits == [10, 5, 25]


def test_orchestrator_volume_yields_20_plus_unique_relevant_results():
    sources = ["openalex", "arxiv", "crossref", "core", "pubmed", "semantic_scholar"]
    adapters = []
    for source_index, source_name in enumerate(sources):
        adapters.append(
            _StubAdapter(
                source_name,
                [
                    _paper(
                        f"Machine learning in healthcare study {source_index}-{paper_index}",
                        "machine learning healthcare diagnosis treatment",
                        sources=[source_name],
                        doi=f"10.1000/{source_index}-{paper_index}",
                    )
                    for paper_index in range(8)
                ],
            )
        )

    orchestrator = SearchOrchestrator.__new__(SearchOrchestrator)
    orchestrator.registry = _StubRegistry(adapters)

    result = orchestrator.search(QUERY)

    assert result["errors"] == {}
    assert len(result["papers"]) >= 20
    dois = [paper["doi"] for paper in result["papers"]]
    assert len(dois) == len(set(dois))


def test_deduplicate_papers_matches_by_normalized_url():
    first = _paper(
        "Machine learning in healthcare",
        "machine learning",
        sources=["crossref"],
        source_url="https://example.org/papers/ml-healthcare/",
    )
    same_url_other_source = _paper(
        "ML in healthcare (preprint version)",
        "machine learning healthcare",
        sources=["arxiv"],
        source_url="http://www.example.org/papers/ml-healthcare",
    )

    unique = deduplicate_papers([first, same_url_other_source])

    assert len(unique) == 1
    assert set(unique[0]["sources"]) == {"crossref", "arxiv"}
