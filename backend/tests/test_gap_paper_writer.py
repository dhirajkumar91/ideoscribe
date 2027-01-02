"""Gap-to-Paper: research proposal papers written from a verified research gap.

Runs the whole step-by-step job against the real manuscript repository on SQLite, with a fake
LLM, a fake library search and a fake gap-eligibility check. No network, no API quota.
"""

from __future__ import annotations

import io
import json
import re
from typing import Any
from uuid import uuid4

import pytest

from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from database.models.research_workspace import ResearchProject
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.gap_development.eligibility import EligibleGapBundle
from research_core.services.manuscript.docx_renderer import render_citations, render_docx
from research_core.services.manuscript.export_service import render_export_bytes
from research_core.services.manuscript.paper_writer import GapPaperService
from research_core.services.manuscript.paper_writer import evidence as ev
from research_core.services.manuscript.paper_writer.text_utils import (
    copies_source,
    normalize_citations,
    strip_leading_heading,
)
from research_core.services.manuscript.schemas import GapPaperCreateInput
from tests.test_phase9_manuscript_services import _sqlite_factory

OWNER = "user-a"
GAP_ID = str(uuid4())

PASSAGE = (
    "We evaluate scattering transform features on dysarthric speech and observe that phase information "
    "degrades sharply for severe speakers, while magnitude features remain comparatively stable across "
    "recording conditions in the TORGO corpus."
)


# ---------------------------------------------------------------- fakes


def FAKE_DESIGN(keys: list[str]) -> dict[str, Any]:
    return {
        "hypotheses": {"caption": "Hypotheses of the study", "rows": [
            {"id": "H1", "statement": "Scattering features keep accuracy for severe speakers", "independent": "Front end",
             "dependent": "Word error rate", "refuted_if": "No difference (p > 0.05)"},
            {"id": "H2", "statement": "Gains persist across corpora", "independent": "Corpus",
             "dependent": "WER gap", "refuted_if": "Gap vanishes on the second corpus"}]},
        "pipeline": {"caption": "Proposed pipeline", "nodes": [
            {"id": "a", "label": "Speech corpus", "role": "input"}, {"id": "b", "label": "Scattering front end", "role": "process"},
            {"id": "c", "label": "Recurrent classifier", "role": "model"}, {"id": "d", "label": "Evaluation", "role": "evaluation"},
            {"id": "x", "label": "", "role": "model"}],
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "d"},
                      {"from": "d", "to": "a"}, {"from": "a", "to": "zz"}]},
        "design": {"caption": "Evaluation design", "rows": [
            {"aspect": "Datasets", "plan": f"Two dysarthric corpora [{keys[0]}] [invented2020fake]"},
            {"aspect": "Metrics", "plan": "Word error rate"}, {"aspect": "Statistics", "plan": "Paired t-test"}]},
        "timeline": {"caption": "Work plan", "tasks": [
            {"label": "Data preparation", "start": 1, "end": 3, "phase": "Data"},
            {"label": "Model development", "start": 3, "end": 7, "phase": "Modelling"},
            {"label": "Evaluation", "start": 8, "end": 6, "phase": "Evaluation"}]},
    }


def FAKE_CONTEXT(keys: list[str]) -> dict[str, Any]:
    return {
        "related": {"caption": "Prior work", "rows": [
            {"key": k, "approach": "Wavelet scattering", "data": "TORGO", "finding": "Stable magnitude cues",
             "limitation": "Small sample"} for k in keys] + [{"key": "nobody2020x", "approach": "x", "data": "y",
                                                               "finding": "z", "limitation": "w"}]},
        "gapmap": {"caption": "Gap map", "center": "Severe dysarthria robustness",
                   "addressed": [{"label": "Magnitude cues are stable", "keys": [keys[0], "nobody2020x"]},
                                 {"label": "Scattering front ends exist", "keys": keys[1:2]}],
                   "open": ["Severe-speaker evaluation", "Cross-corpus robustness"]},
        "threats": {"caption": "Threats", "rows": [
            {"threat": "Small corpora", "type": "external", "mitigation": "Cross-corpus tests"},
            {"threat": "Speaker overlap", "type": "internal", "mitigation": "Speaker-independent splits"}]},
    }


class FakeLLM(LLMProvider):
    """Answers the three prompt kinds the paper writer sends."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate(self, prompt, **kwargs) -> LLMResponse:  # type: ignore[override]
        self.calls.append(prompt)
        if "taking reading notes" in prompt:
            papers = re.findall(r"^PAPER (P\d+):", prompt, flags=re.M)
            cards = []
            for ref in papers:
                cards.append({"paper": ref, "kind": "finding", "fact": f"Study {ref} reports that magnitude cues stay stable for severe speakers.", "page": 4})
                cards.append({"paper": ref, "kind": "method", "fact": f"Study {ref} applies a wavelet scattering front end before a recurrent classifier.", "page": None})
            # A card that copies the source word for word must be discarded.
            cards.append({"paper": papers[0], "kind": "finding", "fact": "phase information degrades sharply for severe speakers, while magnitude features remain comparatively stable", "page": 2})
            cards.append({"paper": "P99", "kind": "finding", "fact": "Unknown paper reference.", "page": 1})
            return LLMResponse(text=json.dumps({"cards": cards}), model="fake", provider="fake")
        if "planning the figures" in prompt:
            keys = re.findall(r"^- ([a-z0-9_.:-]+): ", prompt.split("PAPERS:")[1], flags=re.M)
            return LLMResponse(text=json.dumps(FAKE_DESIGN(keys)), model="fake", provider="fake")
        if "literature comparison" in prompt:
            keys = re.findall(r"^- ([a-z0-9_.:-]+): ", prompt.split("PAPERS:")[1], flags=re.M)
            return LLMResponse(text=json.dumps(FAKE_CONTEXT(keys)), model="fake", provider="fake")
        if "Write its front matter" in prompt:
            abstract = " ".join(["This proposal outlines a study of robust acoustic features for severe dysarthric speech."] * 8)
            return LLMResponse(
                text=json.dumps({"title": "Robust Scattering Features for Severe Dysarthric Speech Recognition",
                                 "abstract": abstract + " [smith2020deep]",
                                 "keywords": ["dysarthria", "scattering transform", "speech recognition"]}),
                model="fake", provider="fake",
            )
        heading = re.search(r"^SECTION TO WRITE: (.+)$", prompt, flags=re.M).group(1)
        keys = re.findall(r"^- ([a-z0-9_.:-]+): ", prompt.split("CITATION LIST")[1], flags=re.M)
        cite = f"[{keys[0]}, {keys[1]}]" if len(keys) > 1 else (f"[{keys[0]}]" if keys else "")
        body = (
            f"## {heading}\n\n"
            f"Prior studies show that magnitude cues are stable for severe speakers {cite}. "
            "A fabricated source must never survive [fake2020invented]. "
            "The proposed study will examine this question with a controlled protocol and clear hypotheses. "
            "We will compare candidate feature sets, report the planned analyses and discuss threats to validity "
            "in a way that a reviewer can check. [RQ1] stays as written.\n\n"
            "### Planned components\n\n- A scattering front end\n- A recurrent classifier"
        )
        return LLMResponse(text=body, model="fake", provider="fake")


def fake_search(query: str, limit: int) -> dict[str, Any]:
    docs = []
    for i in range(4):
        docs.append(
            {
                "document_id": DOC_IDS[i],
                "title": f"Paper {i} on dysarthric speech",
                "authors": [f"Ann Smith{i}", "Bo Lee"],
                "published_date": f"202{i}-05-01",
                "source_name": "arXiv",
                "source_url": f"https://example.org/{i}",
                "abstract": "An abstract about dysarthric speech features.",
                "document_relevance_score": 0.9 - i * 0.1,
                "relevant_passages": [{"blocks": [{"text": PASSAGE, "page_number": 3}]}],
            }
        )
    return {"results": docs[:limit], "relevant_tables": [], "relevant_figures": []}


DOC_IDS = [str(uuid4()) for _ in range(4)]


class FakeEligibility:
    def __init__(self, project_id: str) -> None:
        self.project_id = project_id

    def verify_gap_eligible_for_development(self, owner_id: str, gap_id: str, **_: Any) -> EligibleGapBundle:
        return EligibleGapBundle(
            gap_id=gap_id,
            project_id=self.project_id,
            owner_id=owner_id,
            external_gap_key="gap-1",
            gap_version_id=None,
            gap_version_number=1,
            finalized_snapshot_id=str(uuid4()),
            snapshot_digest="a" * 64,
            snapshot={
                "title": "Phase invariance under severe dysarthria",
                "description": "Standard features degrade under irregular articulation in severe dysarthria.",
                "research_question": "Do scattering features stay robust for severe dysarthric speakers?",
                "primary_dimension": "methodological",
                "supporting_evidence": [{"explanation": "Few studies test severe speakers separately."}],
                "contradicting_evidence": [],
                "known_limitations": ["Small public corpora"],
                "unresolved_assumptions": [],
                "final_notes": "",
            },
            gap_summary={},
            verification_reports=[],
        )


# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def env():
    factory = _sqlite_factory()
    with factory() as s:
        with s.begin():
            proj = ResearchProject(owner_id=OWNER, external_id=f"ext-{uuid4().hex[:6]}", name="Dysarthria")
            s.add(proj)
            s.flush()
            project_id = str(proj.id)
    repo = PostgresManuscriptRepository(session_factory=factory)
    # The library documents table (tsvector) is PostgreSQL-only; serve its metadata from memory.
    repo.get_library_documents = lambda ids: {  # type: ignore[method-assign]
        d: {"id": d, "title": None, "authors": [], "published_date": None, "source_name": "arXiv",
            "doi": "10.1000/x" if d == DOC_IDS[0] else None, "source_url": None}
        for d in ids
    }
    llm = FakeLLM()

    def make(search=fake_search, llm=llm):
        return GapPaperService(
            repo, llm_provider=llm, search_fn=search,
            eligibility=FakeEligibility(project_id), development_loader=lambda o, g: {},
        )

    return {"repo": repo, "make": make, "llm": llm}


def _run_to_end(svc: GapPaperService, ms_id: str, limit: int = 60) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for _ in range(limit):
        result = svc.advance(owner_id=OWNER, manuscript_id=ms_id)
        if result["state"]["status"] != "running":
            return result
    raise AssertionError("generation did not finish")


# ---------------------------------------------------------------- end to end


def test_full_proposal_generation(env) -> None:
    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    assert ms["manuscript_type"] == "research_proposal"
    assert ms["source_gap_id"] == GAP_ID
    assert ms["status"] == "generating"

    result = _run_to_end(svc, ms["id"])
    state = result["state"]
    assert state["status"] == "completed", state.get("error")
    assert all(s["status"] == "done" for s in state["steps"])
    assert any(s["kind"] == "cards" for s in state["steps"])

    # Copied and unknown-paper cards were discarded; passages dropped once notes exist.
    assert state["cards"] and not any("degrades sharply" in c["fact"] for c in state["cards"])
    assert all("passages" not in p for p in state["papers"])

    repo = env["repo"]
    final = repo.get_manuscript(OWNER, ms["id"])
    assert final["status"] == "review_required"
    assert final["title"].startswith("Robust Scattering Features")
    assert state["keywords"] == ["dysarthria", "scattering transform", "speech recognition"]

    sections = {s["section_type"]: s for s in repo.list_sections(OWNER, ms["id"])}
    assert list(sections)[0] == "abstract" and list(sections)[-1] == "references"
    for st in ("introduction", "related_work", "methodology", "experimental_setup", "conclusion"):
        body = sections[st]["content"]
        assert body and not body.startswith("#")  # repeated heading removed
        assert "fake2020invented" not in body  # invented citation removed
        assert "[RQ1]" in body  # non-citation brackets untouched
        assert re.search(r"\[[a-z0-9]+\]\[[a-z0-9]+\]", body)  # "[a, b]" split into "[a][b]"
    assert "[smith2020deep]" not in sections["abstract"]["content"]
    assert sections["references"]["content"].startswith("[1]")

    citations = repo.list_citations(OWNER, ms["id"])
    assert {c["paper_id"] for c in citations} == set(DOC_IDS)
    assert any(c["doi"] == "10.1000/x" for c in citations)

    versions = repo.list_manuscript_versions(OWNER, ms["id"])
    assert len(versions) == 1 and versions[0]["structured_content"]["keywords"]

    # Figures and tables: planned before writing, validated, numbered in reading order, placed by marker.
    visuals = {v["key"]: v for v in state["visuals"]}
    assert set(visuals) == {"related", "gapmap", "hypotheses", "pipeline", "design", "timeline", "threats"}
    assert [visuals[k]["number"] for k in ("gapmap", "pipeline", "timeline")] == [1, 2, 3]
    assert [visuals[k]["number"] for k in ("related", "hypotheses", "design", "threats")] == [1, 2, 3, 4]
    assert {n["id"] for n in visuals["pipeline"]["spec"]["nodes"]} == {"a", "b", "c", "d"}  # empty node dropped
    assert ("d", "a") in {(e["from"], e["to"]) for e in visuals["pipeline"]["spec"]["edges"]}  # cycles are cut at layout
    assert all("nobody2020x" not in row[0] for row in visuals["related"]["rows"])  # unknown paper row dropped
    assert "invented2020fake" not in visuals["design"]["rows"][0][1]
    assert visuals["timeline"]["spec"]["tasks"][2]["start"] == 6  # reversed months repaired
    assert "{{figure:pipeline}}" in sections["methodology"]["content"]
    assert sections["experimental_setup"]["content"].count("{{") == 2
    assert "{{" not in sections["introduction"]["content"]
    method_prompt = next(p for p in env["llm"].calls if "SECTION TO WRITE: 5." in p)
    assert "Fig. 2" in method_prompt and "{{figure:pipeline}}" in method_prompt
    assert versions[0]["structured_content"]["visuals"]

    # Every writing prompt carries the proposal honesty rules.
    section_prompts = [p for p in env["llm"].calls if "SECTION TO WRITE" in p]
    assert len(section_prompts) == 10
    assert all("has NOT been carried out" in p and "Use ONLY keys" in p for p in section_prompts)


def test_docx_export_of_generated_version(env) -> None:
    import docx

    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    _run_to_end(svc, ms["id"])
    repo = env["repo"]
    final = repo.get_manuscript(OWNER, ms["id"])
    version = repo.list_manuscript_versions(OWNER, ms["id"])[0]

    data = render_export_bytes(final, version, "docx", "")
    doc = docx.Document(io.BytesIO(data))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Index Terms—dysarthria" in text
    assert "References" in text and "[1]" in text
    assert not re.search(r"\[[a-z][a-z0-9]{3,}\]", text)  # no raw citation keys left
    assert any(p.style.name == "List Bullet" for p in doc.paragraphs)


def test_docx_and_pdf_exports_contain_figures_tables_and_numbered_citations(env) -> None:
    import docx
    import pymupdf

    svc = env["make"]()
    ms = svc.create_from_gap(
        owner_id=OWNER, gap_id=GAP_ID,
        payload=GapPaperCreateInput(length="short", authors="A. Author, B. Author", affiliation="Example University"),
    )
    _run_to_end(svc, ms["id"])
    repo = env["repo"]
    final = repo.get_manuscript(OWNER, ms["id"])
    version = repo.list_manuscript_versions(OWNER, ms["id"])[0]

    doc = docx.Document(io.BytesIO(render_export_bytes(final, version, "docx", "")))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert len(doc.inline_shapes) == 3 and len(doc.tables) == 4
    assert "Fig. 2. Proposed pipeline." in text and "Table 1. Prior work." in text
    assert "A. Author, B. Author" in text and "RESEARCH PROPOSAL" in text
    assert any(h.text.startswith("2.1 ") for h in doc.paragraphs if h.style.name == "Heading 2")
    assert "{{" not in text

    pdf = render_export_bytes(final, version, "pdf", "")
    assert pdf.startswith(b"%PDF")
    document = pymupdf.open(stream=pdf, filetype="pdf")
    pdf_text = "".join(page.get_text() for page in document)
    assert sum(len(page.get_images()) for page in document) == 3
    assert "Fig. 3." in pdf_text and "Table 4." in pdf_text and "References" in pdf_text
    assert "Index Terms" in pdf_text and "{{" not in pdf_text
    assert not re.search(r"\[[a-z][a-z0-9]{3,}\]", pdf_text)  # citations are numbers, never raw keys
    assert pdf == render_export_bytes(final, version, "pdf", "")  # deterministic re-render for downloads

    markdown = render_export_bytes(final, version, "markdown", "").decode()
    assert "**Table 2.**" in markdown and "| ID | Hypothesis |" in markdown and "{{" not in markdown


def test_visual_planning_failure_is_skipped_not_fatal(env) -> None:
    class NoVisuals(FakeLLM):
        def generate(self, prompt, **kwargs):  # type: ignore[override]
            if "planning the figures" in prompt or "literature comparison" in prompt:
                self.calls.append(prompt)
                return LLMResponse(text="not json", model="fake", provider="fake")
            return super().generate(prompt, **kwargs)

    svc = env["make"](llm=NoVisuals())
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    result = _run_to_end(svc, ms["id"])
    assert result["state"]["status"] == "completed"
    assert result["state"]["visuals"] == []
    skipped = [s for s in result["state"]["steps"] if s["kind"] == "visuals"]
    assert all(s["detail"].startswith("Skipped") and s["attempts"] == 3 for s in skipped)


def test_too_few_papers_fails_without_retries_and_can_resume(env) -> None:
    svc = env["make"](search=lambda q, n: {"results": fake_search(q, n)["results"][:1]})
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput())
    result = _run_to_end(svc, ms["id"])
    assert result["state"]["status"] == "failed"
    failed = next(s for s in result["state"]["steps"] if s["status"] == "failed")
    assert failed["id"] == "select" and failed["attempts"] == 1
    assert "research chat" in result["state"]["error"]

    resumed = svc.retry(owner_id=OWNER, manuscript_id=ms["id"])
    assert resumed["state"]["status"] == "running"
    assert "error" not in resumed["state"]


def test_concurrent_advance_is_refused_while_lease_is_held(env) -> None:
    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput())
    assert env["repo"].claim_generation_lease(OWNER, ms["id"], lease_seconds=120) is not None
    result = svc.advance(owner_id=OWNER, manuscript_id=ms["id"])
    assert result["busy"] is True and result["ran"] is None


def test_other_owner_cannot_advance(env) -> None:
    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput())
    from research_core.exceptions import AnalysisNotFoundError

    with pytest.raises(AnalysisNotFoundError):
        svc.advance(owner_id="user-b", manuscript_id=ms["id"])


def test_regenerate_keeps_researcher_text_as_suggestion(env) -> None:
    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    _run_to_end(svc, ms["id"])
    repo = env["repo"]
    intro = next(s for s in repo.list_sections(OWNER, ms["id"]) if s["section_type"] == "introduction")
    repo.update_section(OWNER, ms["id"], intro["section_id"], {"content": "My own words.", "ai_generated": False})

    updated = svc.regenerate_section(owner_id=OWNER, manuscript_id=ms["id"], section_id=intro["section_id"], instruction="Shorter")
    assert updated["content"] == "My own words."
    assert updated["pending_suggestion"]
    assert "REVISION REQUEST: Shorter" in env["llm"].calls[-1]


# ---------------------------------------------------------------- helpers


def test_normalize_citations() -> None:
    allowed = {"smith2020deep", "lee2021graph"}
    text, used, dropped = normalize_citations(
        "A [smith2020deep; lee2021graph], B [jones2019fake], C [Lee2021Graph, p.4], D [MISSING: x], E [RQ2], F [1].",
        allowed,
    )
    assert text == "A [smith2020deep][lee2021graph], B, C [lee2021graph], D [MISSING: x], E [RQ2], F [1]."
    assert used == ["smith2020deep", "lee2021graph"]
    assert dropped == ["jones2019fake"]


def test_strip_leading_heading_and_demote() -> None:
    assert strip_leading_heading("## 2. Related Work\n\nBody\n## Sub", "2. Related Work") == "Body\n### Sub"
    assert strip_leading_heading("Related Work\nBody", "2. Related Work") == "Body"


def test_copies_source() -> None:
    assert copies_source("as noted, phase information degrades sharply for severe speakers while", PASSAGE)
    assert not copies_source("Phase cues become unreliable for the most severe speakers.", PASSAGE)


def test_render_citations_styles() -> None:
    numbers = {"a2020x": 1, "b2021y": 2}
    metas = {"a2020x": {"authors": ["Ann Smith"], "year": "2020"}, "b2021y": {"authors": ["Bo Lee", "C D", "E F"], "year": "2021"}}
    assert render_citations("X [b2021y][a2020x].", style="IEEE", numbers=numbers, metas=metas) == "X [1], [2]."
    assert render_citations("X [a2020x][b2021y].", style="Vancouver", numbers=numbers, metas=metas) == "X [1,2]."
    assert render_citations("X [a2020x][b2021y].", style="APA 7", numbers=numbers, metas=metas) == "X (Smith, 2020; Lee et al., 2021)."
    assert render_citations("X [zzz2020q].", style="IEEE", numbers=numbers, metas=metas) == "X."


def test_render_docx_lists_only_cited_references() -> None:
    import docx

    data = render_docx(
        title="T", abstract="Abstract text.", keywords=[],
        sections=[{"section_type": "introduction", "heading": "1. Introduction", "content": "Uses [b2021y] **bold** *it*."}],
        citations=[
            {"citation_key": "a2020x", "bibliographic_metadata": {"title": "Uncited", "authors": ["A"], "year": "2020"}},
            {"citation_key": "b2021y", "bibliographic_metadata": {"title": "Cited", "authors": ["B"], "year": "2021"}},
        ],
        citation_style="IEEE",
    )
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    assert "Uses [1] bold it." in text
    assert "Cited" in text and "Uncited" not in text


def test_build_queries_dedupes() -> None:
    queries = ev.build_queries({"title": "Gap A", "research_question": "gap a", "description": "d"})
    assert queries == ["Gap A", "Gap A methods datasets evaluation"]


# ---------------------------------------------------------------- typesetting helpers


def test_math_runs_typesets_common_latex() -> None:
    from research_core.services.manuscript.mathtext import math_plain, math_runs

    runs = math_runs(r"H(W) = -\sum_{w \in V} p(w) \log_2 p(w)")
    text = "".join(t for t, _ in runs)
    assert "Σ" in text and "∈" in text and "log" in text and "−" in text
    assert ("w ∈ V", frozenset({"sub"})) in [(t.strip(), f) for t, f in runs if "sub" in f] or any(
        "sub" in f and "∈" in t for t, f in runs)
    assert any(t == "H" and "i" in f for t, f in runs)  # variables italic
    assert not any(t == "log" and "i" in f for t, f in runs)  # function names upright
    assert math_plain(r"\frac{a+b}{c}") == "(a + b)/c"
    assert "ℒ" in math_plain(r"\mathcal{L}_{adv} = \lambda \cdot x^2")
    assert math_plain(r"\unknowncmd{x}") == "unknowncmdx"


def test_parse_blocks_handles_headings_equations_markers_and_lists() -> None:
    from research_core.services.manuscript.paper_markup import parse_blocks

    blocks = parse_blocks(
        "Intro text.\n\n### 1. Corpus Construction\nBody $x_i$ here.\n\n$$a = b$$\n\n"
        "See Table 1. {{table:design}}\n\n- one\n  - nested\n- two\n\n**Problem definition.** Text\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |"
    )
    kinds = [b["t"] for b in blocks]
    assert kinds == ["p", "h3", "p", "eq", "p", "visual", "ul", "p", "mdtable"]
    assert blocks[1]["text"] == "Corpus Construction"
    assert blocks[5] == {"t": "visual", "kind": "table", "key": "design"}
    assert blocks[6]["items"] == [(0, "one"), (1, "nested"), (0, "two")]
    assert blocks[8]["rows"] == [["1", "2"]]


def test_ensure_markers_places_dedupes_and_drops_unknown() -> None:
    from research_core.services.manuscript.paper_writer.visuals import ensure_markers

    visuals = [{"key": "design", "kind": "table", "number": 3}, {"key": "timeline", "kind": "figure", "number": 2}]
    text = "First paragraph.\n\nAs Table 3 shows, many things.\n\nLast. {{figure:ghost}}\n\n{{table:design}}\n{{table:design}}"
    out = ensure_markers(text, visuals)
    assert out.count("{{table:design}}") == 1 and "ghost" not in out
    paragraphs = out.split("\n\n")
    assert paragraphs[-1] == "{{figure:timeline}}"  # never mentioned -> end of section


def test_reference_venues_hide_discovery_sources() -> None:
    from research_core.services.manuscript.citation_manager import clean_venue, format_citation_entry

    assert clean_venue({"venue": "openalex"}) == ""
    assert clean_venue({"venue": "arxiv", "arxiv_id": "2401.01234"}) == "arXiv preprint arXiv:2401.01234"
    entry = format_citation_entry(meta={"title": "T", "authors": ["Ann Lee"], "year": "2024", "venue": "core"},
                                  style="IEEE", number=1)
    assert "core" not in entry


def test_figures_render_to_png() -> None:
    from research_core.services.manuscript.figures import figure_png

    flow = {"figure_type": "flow", "spec": {"nodes": [{"id": "a", "label": "A", "group": "input"},
                                                       {"id": "b", "label": "B", "group": "model"},
                                                       {"id": "c", "label": "C", "group": "evaluation"}],
                                             "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"},
                                                       {"from": "a", "to": "c", "label": "skip"}]}}
    png, w, h = figure_png(flow)
    assert png.startswith(b"\x89PNG") and w > 0 and h > 0


def test_figure_preview_is_owner_scoped(env) -> None:
    from research_core.exceptions import AnalysisNotFoundError

    svc = env["make"]()
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    _run_to_end(svc, ms["id"])
    assert svc.figure_png(owner_id=OWNER, manuscript_id=ms["id"], key="gapmap").startswith(b"\x89PNG")
    with pytest.raises(AnalysisNotFoundError):
        svc.figure_png(owner_id="someone-else", manuscript_id=ms["id"], key="gapmap")
    with pytest.raises(AnalysisNotFoundError):
        svc.figure_png(owner_id=OWNER, manuscript_id=ms["id"], key="related")  # a table, not a figure


def test_add_figures_to_a_paper_written_without_them(env) -> None:
    class NoVisualsAtFirst(FakeLLM):
        allow = False

        def generate(self, prompt, **kwargs):  # type: ignore[override]
            if ("planning the figures" in prompt or "literature comparison" in prompt) and not self.allow:
                self.calls.append(prompt)
                return LLMResponse(text="{}", model="fake", provider="fake")
            return super().generate(prompt, **kwargs)

    llm = NoVisualsAtFirst()
    svc = env["make"](llm=llm)
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    assert _run_to_end(svc, ms["id"])["state"]["visuals"] == []
    repo = env["repo"]
    before = {s["section_type"]: s["content"] for s in repo.list_sections(OWNER, ms["id"])}
    calls_before = len(llm.calls)

    llm.allow = True
    queued = svc.add_figures(owner_id=OWNER, manuscript_id=ms["id"])
    assert queued["state"]["status"] == "running"
    result = _run_to_end(svc, ms["id"])
    assert result["state"]["status"] == "completed"
    assert len(result["state"]["visuals"]) == 7
    assert len(llm.calls) - calls_before == 2  # only the two planning calls, no section is rewritten

    after = {s["section_type"]: s["content"] for s in repo.list_sections(OWNER, ms["id"])}
    assert after["methodology"].startswith(before["methodology"].split("\n\n")[0])
    assert "{{figure:pipeline}}" in after["methodology"] and "{{table:threats}}" in after["limitations"]
    assert after["introduction"] == before["introduction"]
    assert len(repo.list_manuscript_versions(OWNER, ms["id"])) == 2

    from research_core.exceptions import ResearchInputValidationError

    running = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    with pytest.raises(ResearchInputValidationError):
        svc.add_figures(owner_id=OWNER, manuscript_id=running["id"])  # still generating


# ---------------------------------------------------------------- the project's own papers


def test_project_papers_are_read_first_and_always_cited(env) -> None:
    """Papers the researcher put in the project (e.g. picked in the chat) are used ahead of search."""
    own = [str(uuid4()), str(uuid4()), str(uuid4())]  # own[2] has no text yet
    repo = env["repo"]
    repo.project_library_papers = lambda owner, project: {  # type: ignore[method-assign]
        "document_ids": [*own, DOC_IDS[0]], "unindexed": ["my-notes.pdf"],
    }
    library = repo.get_library_documents
    repo.get_library_documents = lambda ids: {  # type: ignore[method-assign]
        **library(ids),
        **{d: {"id": d, "title": f"Chosen paper {i}", "authors": ["Cara Diaz"], "published_date": "2023-02-01",
               "source_name": "arXiv", "doi": None, "source_url": None,
               "abstract": "" if d == own[2] else "A chosen abstract about severe dysarthria."}
           for i, d in enumerate(own) if d in ids},
    }
    asked: list[tuple[str, list[str]]] = []

    def passages_in(query: str, ids: list[str], per_document: int) -> dict[str, Any]:
        asked.append((query, ids))
        return {own[0]: [{"blocks": [{"text": PASSAGE, "page_number": 2}]}]}

    svc = GapPaperService(
        repo, llm_provider=env["llm"], search_fn=fake_search, passages_fn=passages_in,
        eligibility=svc_eligibility(env), development_loader=lambda o, g: {},
    )
    ms = svc.create_from_gap(owner_id=OWNER, gap_id=GAP_ID, payload=GapPaperCreateInput(length="short"))
    state = ms["generation_state"]
    assert state["steps"][0]["kind"] == "project"
    assert state["project_papers"]["unindexed"] == ["my-notes.pdf"]

    result = _run_to_end(svc, ms["id"])
    state = result["state"]
    assert state["status"] == "completed", state.get("error")
    assert asked and asked[0][1] == [*own, DOC_IDS[0]]
    assert "2 of your project's paper(s)" in state["steps"][0]["detail"]

    chosen = [p["document_id"] for p in state["papers"]]
    assert chosen[:2] == own[:2]  # the project's readable papers lead, in the project's order
    assert own[2] not in chosen  # nothing to read or cite
    assert next(p for p in state["papers"] if p["document_id"] == DOC_IDS[0])["from_project"]
    cited = {c["paper_id"] for c in repo.list_citations(OWNER, ms["id"])}
    assert set(own[:2]) <= cited
    select = next(s for s in state["steps"] if s["id"] == "select")
    assert "(3 from your project)" in select["detail"]


def svc_eligibility(env) -> FakeEligibility:
    return env["make"]()._eligibility


def test_select_papers_keeps_all_project_papers_then_fills_by_relevance() -> None:
    own = [{"document_id": f"o{i}", "abstract": "x", "from_project": True, "queries": []} for i in range(3)]
    found = [{"document_id": f"f{i}", "abstract": "x", "queries": ["q"] * (i % 2 + 1), "score": i} for i in range(4)]
    picked = [p["document_id"] for p in ev.select_papers(found + own, limit=5)]
    assert picked == ["o0", "o1", "o2", "f3", "f1"]
    # More project papers than the limit: all of them stay, nothing found by search is added.
    assert [p["document_id"] for p in ev.select_papers(own, limit=2)] == ["o0", "o1", "o2"]
