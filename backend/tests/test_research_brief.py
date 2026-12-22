from summarization.research_brief import (
    brief_to_legacy,
    build_brief_prompt,
    clean_brief,
    clean_text,
    extractive_brief,
)

DOC_ID = "d774da6d-6df6-4f54-a3bd-9cbee22c3489"

EVIDENCE = {
    "document_id": DOC_ID,
    "title": "Covid-19 Confirmed, Recovered, Death Cases in India: Ratio Analysis",
    "authors": ["A. Author", "B. Author", "C. Author", "D. Author"],
    "published_date": "2020-06-01",
    "pages": [1, 2, 3, 4],
    "passages": [
        {
            "section": "Abstract",
            "page": 1,
            "text": (
                "This study analyses COVID-19 confirmed, recovered and death cases in India "
                "from 15 February to 16 May 2020 using ratio analysis. Confirmed cases rose "
                "to 90,648 while the death to confirmed ratio stayed near 3%."
            ),
        },
        {
            "section": "Methods",
            "page": 2,
            "text": "We applied ratio analysis to weekly national and state-level totals from official bulletins.",
        },
        {
            "section": "Results",
            "page": 3,
            "text": "The recovered to confirmed ratio peaked at 13% on 14 March and fell to 7.23% on 21 March.",
        },
        {
            "section": "Conclusion",
            "page": 4,
            "text": (
                "A limitation of this work is that it covers only the first months of the pandemic. "
                "Future research should extend the analysis to later waves."
            ),
        },
    ],
    "tables": [],
    "study_profile": {"methodology": "Ratio Analysis", "sample_or_dataset": None},
}


def test_clean_text_removes_ids_markers_and_placeholders():
    raw = f"Methodology was applied (document {DOC_ID}) to national data [1][3, 4]. "
    assert clean_text(raw) == "Methodology was applied to national data."
    assert clean_text("Not reported") == ""
    assert clean_text("Not supported by the retrieved evidence.") == ""
    assert clean_text("mid‑May") == "mid-May"


def test_clean_brief_validates_shapes_pages_and_facts():
    data = {
        "tldr": "The paper tracks India's early COVID-19 counts [1].",
        "relevance": "Gives weekly case ratios for India.",
        "at_a_glance": {"paper_type": "empirical study", "data": "not reported", "period": "Feb-May 2020"},
        "key_findings": [
            {"text": "Cases reached 90,648 by 16 May.", "page": 1},
            {"text": "Cases reached 90,648 by 16 May.", "page": 1},  # duplicate
            {"text": "Ratio peaked at 13%.", "page": 99},  # page not in evidence
            "A plain string finding.",
            {"text": "", "page": 2},
        ],
        "methods": ["Ratio analysis."],
        "limitations": "Covers two months only. No causal model is used.",
        "future_work": [],
        "topics": ["case ratios", "x"],
    }
    brief = clean_brief(data, EVIDENCE)
    assert brief["overview"] == "The paper tracks India's early COVID-19 counts."
    assert brief["facts"] == [
        {"label": "Paper type", "value": "empirical study"},
        {"label": "Period", "value": "Feb-May 2020"},
    ]
    assert brief["key_findings"] == [
        {"text": "Cases reached 90,648 by 16 May.", "page": 1},
        {"text": "Ratio peaked at 13%.", "page": None},
        {"text": "A plain string finding.", "page": None},
    ]
    assert brief["limitations"] == ["Covers two months only.", "No causal model is used."]
    assert brief["topics"] == ["case ratios"]


def test_clean_brief_rejects_output_without_tldr():
    assert clean_brief({"tldr": "", "key_findings": ["x"]}, EVIDENCE) is None
    assert clean_brief({"executive_synthesis": "old format"}, EVIDENCE) is None


def test_prompt_puts_instructions_before_evidence_and_hides_ids():
    prompt = build_brief_prompt("covid india", EVIDENCE)
    assert prompt.index("Return a JSON object") < prompt.index("PAPER EVIDENCE:")
    assert DOC_ID not in prompt
    assert "[Results, p. 3]" in prompt
    assert "and 1 more" in prompt


def test_extractive_brief_uses_only_paper_sentences():
    brief = extractive_brief(EVIDENCE)
    assert brief["overview"].startswith("This study analyses COVID-19")
    assert any("13%" in f["text"] and f["page"] == 3 for f in brief["key_findings"])
    assert any("only the first months" in item for item in brief["limitations"])
    assert any("later waves" in item for item in brief["future_work"])
    assert {"label": "Approach", "value": "Ratio Analysis"} in brief["facts"]


def test_legacy_fields_have_no_boilerplate():
    brief = clean_brief({"tldr": "Short.", "key_findings": [{"text": "Finding.", "page": 2}]}, EVIDENCE)
    legacy = brief_to_legacy(brief, DOC_ID)
    assert legacy["executive_synthesis"] == "Short."
    assert legacy["key_findings_methods_quantitative_highlights"] == "• Finding."
    assert legacy["research_gaps_limitations"] == ""
    assert legacy["citations"][0]["page_number"] == 2


# Real shapes seen in saved summaries.
from summarization.research_brief import scrub_ids, split_points, tidy_legacy_text  # noqa: E402


def test_scrub_ids_handles_model_id_variants():
    nb = "‑"
    assert scrub_ids(f"The 2026 study (c00881f3{nb}9280{nb}4eb0{nb}8d4b{nb}8010cc8fc916) shows") == "The 2026 study shows"
    assert scrub_ids(f"data (document {DOC_ID}, FINDINGS) [1].") == "data."
    assert scrub_ids("spanning May (table b0c76a26-3723-4b57-9407-3425744dba64, page 2).") == "spanning May (page 2)."
    assert scrub_ids("Table 27b2097e-9cf6-4923-860a-3139dc85563e (page 2-2) listed 39 rows") == "a table (page 2) listed 39 rows"
    assert scrub_ids('modelling (document 97c3c09a-..., "overview"). Next') == "modelling. Next"
    assert scrub_ids('growth【"":"","quote_snippet":"x"} (1). Health') == "growth. Health"
    assert scrub_ids("See Table 3 on page 4.") == "See Table 3 on page 4."


def test_split_points_only_splits_real_lists():
    packed = "1. Language scope: English only. 2. Dataset diversity: three sets at 99.5 %. 3. Severity: none."
    assert split_points(packed) == [
        "Language scope: English only.",
        "Dataset diversity: three sets at 99.5 %.",
        "Severity: none.",
    ]
    assert split_points("Accuracy was 99.73 % in Table 3. Results improved.") == [
        "Accuracy was 99.73 % in Table 3. Results improved."
    ]
    assert split_points("• a point\n• another point") == ["a point", "another point"]


def test_clean_brief_unpacks_a_packed_limitation():
    brief = clean_brief({"tldr": "T.", "limitations": ["1. First reason. 2. Second reason."]}, EVIDENCE)
    assert brief["limitations"] == ["First reason.", "Second reason."]


def test_tidy_legacy_text_puts_each_point_on_its_own_line():
    assert tidy_legacy_text("1. One thing. 2. Another thing.", as_points=True) == "• One thing.\n• Another thing."
    assert tidy_legacy_text("Single paragraph only.", as_points=True) == "Single paragraph only."


def test_brief_evidence_reaches_every_section_of_a_long_paper():
    from summarization.summarizer import _paper_outline, _select_brief_chunks

    sections = ["Abstract", "Introduction", "Related Work", "Data", "Methods",
                "Experiments", "Results", "Discussion", "Conclusion", "References"]
    chunks = [
        {"chunk_index": i * 3 + j, "section_title": title, "content": f"{title} text {j}. " + "word " * 400}
        for i, title in enumerate(sections) for j in range(3)
    ]
    selected = _select_brief_chunks(chunks, query_terms=[], max_chars=8000)
    covered = {c["section_title"] for c in selected}
    assert covered == set(sections) - {"References"}
    assert sum(len(c["content"]) for c in selected) <= 8000
    assert [c["chunk_index"] for c in selected] == sorted(c["chunk_index"] for c in selected)
    assert _paper_outline(chunks) == sections[:-1]
