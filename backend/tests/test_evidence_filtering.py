from database.search_repository import (
    extract_lexical_terms,
    normalize_lexical_query,
    partition_lexical_terms,
)
from retrieval.evidence_filtering import (
    filter_evidence_chunks,
    is_low_quality_chunk,
    is_non_evidentiary_chunk,
)


def test_normalize_lexical_query_collapses_whitespace_and_separators():
    assert normalize_lexical_query("  COVID-19   screen_time / habits\n") == (
        "COVID 19 screen time habits"
    )


def test_extract_lexical_terms_drops_split_numeric_noise_when_alpha_present():
    _, terms = extract_lexical_terms("COVID-19 screen time in medical students")
    assert "covid" in terms
    assert "19" not in terms
    assert "screen" in terms
    assert "time" in terms


def test_partition_lexical_terms_separates_generic_framing_words():
    specific, generic = partition_lexical_terms(
        ["machine", "learning", "applications", "healthcare"]
    )
    assert specific == ["machine", "learning", "healthcare"]
    assert generic == ["applications"]


def test_non_evidentiary_section_filters_authorship_and_ethics():
    assert is_non_evidentiary_chunk({"section_title": "Authorship contribution"})
    assert is_non_evidentiary_chunk({"section_title": "7. Declaration of competing interest"})
    assert is_non_evidentiary_chunk({"section_title": "Ethics statement"})
    assert not is_non_evidentiary_chunk({"section_title": "3. Results and Discussion"})


def test_low_quality_chunk_rejects_noise_and_preserves_short_findings():
    assert is_low_quality_chunk({"content": "pg. 568"})
    assert is_low_quality_chunk({"content": "0.00%\n10.00%\n20.00%\n30.00%\n40.00%"})
    assert is_low_quality_chunk({
        "content": "E-ISSN: 2582-2160 | Website: www.ijfmr.com | Email: editor@ijfmr.com"
    })
    assert is_low_quality_chunk({
        "content": (
            "Daniel Kovac: conceptualization, methodology, software, validation, "
            "formal analysis, visualization, writing – review & editing."
        )
    })

    short_finding = {
        "section_title": "Results",
        "content": (
            "wav2vec2-BASE. These results suggest that DistilALHuBERT maintains "
            "a modest but consistent advantage across datasets."
        ),
    }
    assert not is_low_quality_chunk(short_finding)
    assert filter_evidence_chunks([short_finding]) == [short_finding]


def test_low_quality_chunk_rejects_misfiled_bibliography_and_footers():
    misfiled_bib = {
        "section_title": "DISCUSSION",
        "content": (
            "Management. 2020 Dec;12(4):70-90.\n"
            "14.\n"
            "Bahkir FA, Grandee SS. Impact of the COVID-19 lockdown on digital "
            "device-related ocular health. Indian journal of ophthalmology. 2020 "
            "Nov;68(11):2378\n"
            "15.\n"
            "Vavvas DG, Sarraf D, Sadda SR, Eliott D, Ehlers JP. Virtual visits."
        ),
    }
    footer_banner = {
        "section_title": "Table 1",
        "content": (
            "208 | IJREAMV06I0262108 DOI : 10.35291/2454-9150.2020.0392 "
            "© 2020, IJREAM All Rights Reserved.\n"
            "International Journal for Research in Engineering Application & Management (IJREAM)"
        ),
    }
    acknowledgment_block = {
        "section_title": "Conclusion",
        "content": (
            "Garaga Srilakshmi, Vadakattu Sai Harsha, Kurakula Nitin, Bera Vamsi Krishna, "
            "Osipilli David Raju I am too profoundly thankful to Aditya Univeristy for giving "
            "the essential assets and a conducive environment for investigate and advancement."
        ),
    }
    chart_ticks = {
        "section_title": "Ratio Analysis",
        "content": "\n".join(
            ["35%", "33.19%", "30%", "25%", "Feb 15th", "Feb", "22nd", "Mar 7th", "Apr 11th"]
        ),
    }

    assert is_low_quality_chunk(misfiled_bib)
    assert is_low_quality_chunk(footer_banner)
    assert is_low_quality_chunk(acknowledgment_block)
    assert is_low_quality_chunk(chart_ticks)
    assert filter_evidence_chunks(
        [misfiled_bib, footer_banner, acknowledgment_block, chart_ticks]
    ) == []


def test_chunk_sections_skips_non_evidentiary_sections_and_boilerplate():
    from ingestion.chunking import chunk_sections
    from ingestion.extraction.heading_utils import is_boilerplate_heading_candidate

    assert is_boilerplate_heading_candidate("ISSN : 2454-9150 Vol-06, Issue-02, May 2020")
    assert is_boilerplate_heading_candidate("Maharashtra, India. sheetal.raut0684@gmail.com")
    assert not is_boilerplate_heading_candidate("1. Introduction")

    sections = [
        {
            "section_title": "1. Results",
            "parent_section_title": None,
            "content": (
                "Confirmed COVID-19 cases in India increased steadily between March "
                "and May 2020 across multiple states with measurable recovery ratios."
            ),
            "page_spans": [{"page_number": 1, "start": 0, "end": 135}],
            "source_spans": [
                {
                    "page_number": 1,
                    "section_text_start": 0,
                    "section_text_end": 135,
                    "page_text_start": 0,
                    "page_text_end": 135,
                }
            ],
        },
        {
            "section_title": "Acknowledgements",
            "parent_section_title": None,
            "content": "We thank the anonymous reviewers and university staff for assistance.",
            "page_spans": [{"page_number": 2, "start": 0, "end": 69}],
            "source_spans": [
                {
                    "page_number": 2,
                    "section_text_start": 0,
                    "section_text_end": 69,
                    "page_text_start": 0,
                    "page_text_end": 69,
                }
            ],
        },
    ]

    chunks = chunk_sections(sections)
    assert len(chunks) == 1
    assert chunks[0]["section_title"] == "1. Results"
