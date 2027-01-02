"""Gap-to-Paper: write a research proposal paper from a verified research gap, one step at a time.

Each call to ``advance`` runs exactly one short step (a library search, one batch of fact cards,
one section, ...) and saves the result, so a paper is built across many short requests. This
fits hosts that cut long requests (Catalyst AppSail ~40 s) and survives restarts: a closed tab or
a restarted server simply resumes at the next pending step.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.citation_manager import CitationManagerService, format_citation_entry
from research_core.services.manuscript.paper_markup import count_display_equations
from research_core.services.manuscript.paper_writer import evidence as ev
from research_core.services.manuscript.paper_writer import visuals as vis
from research_core.services.manuscript.paper_writer.templates import (
    MAX_CARDS_PER_SECTION,
    MAX_PAPERS,
    PROPOSAL_OUTLINE,
)
from research_core.services.manuscript.paper_writer.writer import (
    _format_development,
    _format_gap,
    select_cards,
    write_front_matter,
    write_section,
)
from research_core.services.manuscript.schemas import GapPaperCreateInput
from research_core.services.manuscript.versioning_service import ManuscriptVersioningService

LEASE_SECONDS = 150
MAX_STEP_ATTEMPTS = 3
MIN_PAPERS = 3
# Papers the researcher put in the project (e.g. picked in the research chat) are always used,
# up to this many, ahead of papers the writer finds by searching the library.
MAX_PROJECT_PAPERS = 24


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _step(step_id: str, kind: str, label: str, **extra: Any) -> dict[str, Any]:
    return {"id": step_id, "kind": kind, "label": label, "status": "pending", "attempts": 0, "detail": "", **extra}


def _trim(value: Any, limit: int = 1200) -> Any:
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, list):
        return [_trim(v, 400) for v in value[:8]]
    if isinstance(value, dict):
        return {k: _trim(v, 600) for k, v in list(value.items())[:12]}
    return value


def _arxiv_id(doc: dict[str, Any]) -> str | None:
    if str(doc.get("source_name") or "").lower() != "arxiv":
        return None
    for candidate in (doc.get("external_id"), doc.get("source_url")):
        match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7})", str(candidate or ""))
        if match:
            return re.sub(r"v\d+$", "", match.group(1))
    return None


class GapPaperService:
    """Creates and advances Gap-to-Paper generation jobs stored on ResearchManuscript rows."""

    def __init__(
        self,
        repository: Any,
        *,
        llm_provider: LLMProvider | None = None,
        search_fn: ev.SearchFn | None = None,
        passages_fn: ev.PassagesFn | None = None,
        eligibility: Any | None = None,
        development_loader: Any | None = None,
    ) -> None:
        self.repo = repository
        self.llm = llm_provider
        self.search = search_fn or ev.default_search
        self.passages_in = passages_fn or ev.default_passages_in_documents
        self._eligibility = eligibility
        self._development_loader = development_loader
        self.versioning = ManuscriptVersioningService(repository)

    # ---- collaborators (lazy so unit tests can inject fakes) ----

    def _eligibility_service(self) -> Any:
        if self._eligibility is None:
            from research_core.services.gap_development.eligibility import VerifiedGapEligibilityService

            self._eligibility = VerifiedGapEligibilityService(session_factory=self.repo._session_factory)
        return self._eligibility

    def _load_development(self, owner_id: str, gap_id: str) -> dict[str, Any]:
        """Approved hypothesis / solution / methodology from the gap's development workspace, if any."""
        if self._development_loader is not None:
            return self._development_loader(owner_id, gap_id) or {}
        try:
            from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository
            from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository

            sf = self.repo._session_factory
            ws = PostgresGapDevelopmentRepository(session_factory=sf).get_workspace_for_gap(owner_id, gap_id)
            if not ws:
                return {}
            lifecycle = PostgresLifecycleRepository(session_factory=sf)
            out: dict[str, Any] = {}
            hyp_id = ws.get("selected_hypothesis_id")
            if hyp_id and (hyp := lifecycle.get_hypothesis(owner_id, hyp_id)) and hyp.get("status") == "approved":
                out["hypothesis"] = {
                    k: _trim(hyp.get(k))
                    for k in ("title", "problem_statement", "hypothesis_statement", "expected_outcome",
                              "measurable_variables", "assumptions", "validation_criteria")
                }
            sol_id = ws.get("selected_solution_id")
            if sol_id and (sol := lifecycle.get_solution_design(owner_id, sol_id)) and sol.get("status") == "approved":
                out["solution"] = {
                    k: _trim(sol.get(k))
                    for k in ("title", "model_strategy", "proposed_approach", "technical_reasoning",
                              "expected_advantages", "limitations", "dataset_requirements", "evaluation_metrics")
                }
            meth_id = ws.get("selected_methodology_id")
            if meth_id and (meth := lifecycle.get_methodology(owner_id, meth_id)):
                out["methodology"] = {
                    k: _trim(meth.get(k))
                    for k in ("title", "proposed_method", "architecture_description", "data_preprocessing",
                              "dataset_split_strategy", "baseline_methods", "training_strategy",
                              "evaluation_metrics", "ablation_studies")
                }
            return out
        except Exception:  # noqa: BLE001 - the development workspace is optional context
            return {}

    def _project_papers(self, owner_id: str, project_id: str) -> dict[str, Any]:
        """The project's papers that are indexed in the library, and those that are not."""
        lookup = getattr(self.repo, "project_library_papers", None)
        if lookup is None:
            return {"document_ids": [], "unindexed": []}
        found = lookup(owner_id, project_id) or {}
        return {
            "document_ids": list(found.get("document_ids") or [])[:MAX_PROJECT_PAPERS],
            "unindexed": list(found.get("unindexed") or []),
        }

    # ---- create ----

    def create_from_gap(self, *, owner_id: str, gap_id: str, payload: GapPaperCreateInput) -> dict[str, Any]:
        bundle = self._eligibility_service().verify_gap_eligible_for_development(owner_id, gap_id)
        snapshot = dict(bundle.snapshot)
        development = self._load_development(owner_id, gap_id)
        queries = ev.build_queries(snapshot)
        project_papers = self._project_papers(owner_id, bundle.project_id)
        project_ids = project_papers["document_ids"]

        steps = [
            *(
                [_step("project", "project", f"Read the {len(project_ids)} paper(s) in this project",
                       query=queries[0], document_ids=project_ids)]
                if project_ids else []
            ),
            *(_step(f"search:{i}", "search", f"Search the library: “{q[:60]}”", query=q) for i, q in enumerate(queries)),
            _step("select", "select", "Choose papers and register citations"),
            # Fact-card steps are inserted after "select", once we know how many papers there are.
            _step("visuals:design", "visuals", "Design figures and tables: hypotheses, architecture, evaluation plan, schedule", which="design"),
            _step("visuals:context", "visuals", "Design figures and tables: related-work comparison, gap map, threats", which="context"),
        ]
        outline = [
            {"section_type": st, "heading": heading, "status": "pending"}
            for st, heading in PROPOSAL_OUTLINE
        ]
        for st, heading in PROPOSAL_OUTLINE:
            if st not in {"abstract", "references"}:
                steps.append(_step(f"section:{st}", "section", f"Write “{heading}”", section_type=st))
        steps.append(_step("front", "front", "Write title, abstract and keywords"))
        steps.append(_step("finalize", "finalize", "Build references and save a version"))

        manuscript = self.repo.create_manuscript(
            {
                "owner_id": owner_id,
                "project_id": bundle.project_id,
                "title": (snapshot.get("title") or "Research proposal")[:400],
                "research_area": payload.research_area,
                "manuscript_type": "research_proposal",
                "target_venue": payload.target_venue,
                "citation_style": payload.citation_style,
                "status": "generating",
                "evidence_snapshot_digest": bundle.snapshot_digest,
                "evidence_snapshot": {
                    "source": "research_gap",
                    "research_gap_id": bundle.gap_id,
                    "finalized_snapshot_id": bundle.finalized_snapshot_id,
                    "gap_version_number": bundle.gap_version_number,
                    "gap": ev.gap_context(snapshot),
                    "development": development,
                },
                "source_gap_id": bundle.gap_id,
                "source_snapshot_id": bundle.finalized_snapshot_id,
                "generation_state": {
                    "kind": "gap_proposal",
                    "status": "running",
                    "settings": {
                        "length": payload.length,
                        "author_note": payload.author_note,
                        "authors": payload.authors,
                        "affiliation": payload.affiliation,
                    },
                    "steps": steps,
                    "project_papers": project_papers,
                    "papers": [],
                    "cards": [],
                    "visuals": [],
                    "keywords": [],
                    "log": [{"at": _now(), "message": "Paper generation started."}],
                    "started_at": _now(),
                    "updated_at": _now(),
                    "lease_until": None,
                },
                "created_by": owner_id,
            }
        )
        self.repo.replace_outline_sections(owner_id, manuscript["id"], outline)
        return self.repo.get_manuscript(owner_id, manuscript["id"]) or manuscript

    # ---- advance ----

    def advance(self, *, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        """Run the next pending step. Returns {"manuscript", "state", "ran", "busy"}."""
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        state = ms.get("generation_state") or {}
        if state.get("kind") != "gap_proposal":
            raise ResearchInputValidationError("This manuscript was not created from a research gap.")
        if state.get("status") in {"completed", "failed", "paused"}:
            return {"manuscript": ms, "state": state, "ran": None, "busy": False}

        claimed = self.repo.claim_generation_lease(owner_id, manuscript_id, lease_seconds=LEASE_SECONDS)
        if claimed is None:
            return {"manuscript": ms, "state": state, "ran": None, "busy": True}
        state = claimed["generation_state"]

        step = next((s for s in state["steps"] if s["status"] == "pending"), None)
        if step is None:
            state["status"] = "completed"
            return self._save(owner_id, manuscript_id, state, ran=None)

        if self.llm is None and step["kind"] in {"cards", "visuals", "section", "front"}:
            state["lease_until"] = None
            self.repo.update_manuscript(owner_id, manuscript_id, {"generation_state": state})
            raise ResearchInputValidationError("No AI provider is configured for paper writing.")

        step["status"] = "running"
        step["attempts"] = int(step.get("attempts") or 0) + 1
        try:
            detail = self._run_step(owner_id, claimed, state, step)
            step["status"] = "done"
            step["detail"] = detail
            step["finished_at"] = _now()
            self._log(state, f"{step['label']}: {detail}")
        except Exception as exc:  # noqa: BLE001 - recorded on the step, retried or surfaced to the user
            message = str(exc)[:300] or exc.__class__.__name__
            step["detail"] = message
            # Input problems (e.g. too few papers) will not fix themselves on retry: stop at once.
            if isinstance(exc, ResearchInputValidationError) or step["attempts"] >= MAX_STEP_ATTEMPTS:
                step["status"] = "failed"
                state["status"] = "failed"
                state["error"] = f"{step['label']} failed: {message}"
            else:
                step["status"] = "pending"
            self._log(state, f"{step['label']} (attempt {step['attempts']}) failed: {message}")

        if all(s["status"] == "done" for s in state["steps"]):
            state["status"] = "completed"
        elif state.get("status") == "running":
            # Honour a pause requested while this step was running.
            fresh = self.repo.get_manuscript(owner_id, manuscript_id) or {}
            if (fresh.get("generation_state") or {}).get("status") == "paused":
                state["status"] = "paused"
        return self._save(owner_id, manuscript_id, state, ran=step["id"])

    def retry(self, *, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        """Resume a failed or paused job: failed steps get a fresh set of attempts."""
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        state = dict(ms.get("generation_state") or {})
        if state.get("kind") != "gap_proposal":
            raise ResearchInputValidationError("This manuscript was not created from a research gap.")
        for step in state.get("steps") or []:
            if step["status"] in {"failed", "running"}:
                step["status"] = "pending"
                step["attempts"] = 0
        if any(s["status"] == "pending" for s in state.get("steps") or []):
            state["status"] = "running"
        state.pop("error", None)
        state["lease_until"] = None
        self._log(state, "Generation resumed.")
        return self._save(owner_id, manuscript_id, state, ran=None)

    def pause(self, *, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        state = dict(ms.get("generation_state") or {})
        if state.get("status") == "running":
            state["status"] = "paused"
            self._log(state, "Generation paused.")
        return self._save(owner_id, manuscript_id, state, ran=None, release=False)

    # ---- regenerate one section after the job ----

    def regenerate_section(
        self, *, owner_id: str, manuscript_id: str, section_id: str, instruction: str = ""
    ) -> dict[str, Any]:
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        sec = self.repo.get_section(owner_id, manuscript_id, section_id)
        if ms is None or sec is None:
            raise AnalysisNotFoundError("Manuscript or section not found.")
        state = ms.get("generation_state") or {}
        if state.get("kind") != "gap_proposal":
            raise ResearchInputValidationError("This manuscript was not created from a research gap.")
        if state.get("status") == "running":
            raise ResearchInputValidationError("Wait until the paper has finished generating.")
        if self.llm is None:
            raise ResearchInputValidationError("No AI provider is configured for paper writing.")
        if sec["section_type"] in {"abstract", "references"}:
            raise ResearchInputValidationError("The abstract and references are produced from the whole paper.")
        draft = self._draft_section(owner_id, ms, state, sec["section_type"], instruction=instruction)
        # A researcher-edited section is never overwritten: the new draft becomes a suggestion.
        if sec.get("content") and not sec.get("ai_generated"):
            updates = {"pending_suggestion": draft["content"], "suggestion_metadata": draft["generation_metadata"]}
        else:
            updates = {
                "content": draft["content"],
                "status": "review_required",
                "ai_generated": True,
                "citation_references": draft["citation_keys"],
                "generation_metadata": draft["generation_metadata"],
            }
        return self.repo.update_section(owner_id, manuscript_id, section_id, updates, actor="ai_writer")  # type: ignore[return-value]

    # ---- figures for a paper written before figures existed ----

    def add_figures(self, *, owner_id: str, manuscript_id: str) -> dict[str, Any]:
        """Queue figure/table planning for a finished paper, reusing its notes; text is not rewritten.

        Markers are inserted into the existing sections and the paper is finalised again (references
        renumbered, a new version saved for review).
        """
        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        state = dict(ms.get("generation_state") or {})
        if state.get("kind") != "gap_proposal":
            raise ResearchInputValidationError("This manuscript was not created from a research gap.")
        if state.get("status") != "completed":
            raise ResearchInputValidationError("Figures can be added once the paper has finished generating.")
        if not state.get("cards"):
            raise ResearchInputValidationError("This paper has no reading notes to build figures from.")
        kept = [s for s in state.get("steps") or [] if s["kind"] not in {"visuals", "place", "finalize"}]
        state["steps"] = [
            *kept,
            _step("visuals:design", "visuals", "Design figures and tables: hypotheses, architecture, evaluation plan, schedule", which="design"),
            _step("visuals:context", "visuals", "Design figures and tables: related-work comparison, gap map, threats", which="context"),
            _step("place", "place", "Place figures and tables in the sections"),
            _step("finalize", "finalize", "Build references and save a version"),
        ]
        state["visuals"] = []
        state["status"] = "running"
        state.pop("error", None)
        state["lease_until"] = None
        self._log(state, "Adding figures and tables to the finished paper.")
        return self._save(owner_id, manuscript_id, state, ran=None)

    # ---- figure preview ----

    def figure_png(self, *, owner_id: str, manuscript_id: str, key: str) -> bytes:
        """PNG of one planned figure, with citation numbers as they currently stand in the text."""
        from research_core.services.manuscript.figures import figure_png
        from research_core.services.manuscript.paper_document import cite_label, citation_order

        ms = self.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        visuals = {v["key"]: v for v in (ms.get("generation_state") or {}).get("visuals") or []}
        visual = visuals.get(key)
        if visual is None or visual.get("kind") != "figure":
            raise AnalysisNotFoundError(f"Figure '{key}' not found.")
        citations = self.repo.list_citations(owner_id, manuscript_id)
        by_key = {c["citation_key"]: c for c in citations}
        order = citation_order(self.repo.list_sections(owner_id, manuscript_id), set(by_key), visuals)
        numbers = {k: i for i, k in enumerate(order, start=1)}
        metas = {k: dict(c.get("bibliographic_metadata") or {}) for k, c in by_key.items()}
        style = ms.get("citation_style") or "IEEE"
        png, _, _ = figure_png(visual, lambda keys: cite_label(keys, style=style, numbers=numbers, metas=metas))
        return png

    # ---- steps ----

    def _run_step(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any], step: dict[str, Any]) -> str:
        kind = step["kind"]
        if kind == "project":
            return self._step_project(state, step)
        if kind == "search":
            return self._step_search(state, step)
        if kind == "select":
            return self._step_select(owner_id, ms, state)
        if kind == "cards":
            return self._step_cards(ms, state, step)
        if kind == "visuals":
            return self._step_visuals(ms, state, step)
        if kind == "place":
            return self._step_place(owner_id, ms, state)
        if kind == "section":
            return self._step_section(owner_id, ms, state, step)
        if kind == "front":
            return self._step_front(owner_id, ms, state)
        if kind == "finalize":
            return self._step_finalize(owner_id, ms, state)
        raise ResearchInputValidationError(f"Unknown generation step '{kind}'.")

    def _step_search(self, state: dict[str, Any], step: dict[str, Any]) -> str:
        length = (state.get("settings") or {}).get("length") or "full"
        result = self.search(step["query"], MAX_PAPERS.get(length, 16))
        found = ev.papers_from_search(result, step["query"])
        state["papers"] = ev.merge_papers(state.get("papers") or [], found)
        return f"{len(found)} paper(s) found, {len(state['papers'])} in total."

    def _step_project(self, state: dict[str, Any], step: dict[str, Any]) -> str:
        ids = list(step.get("document_ids") or [])
        passages = self.passages_in(step["query"], ids, 3)
        library = self.repo.get_library_documents(ids)
        found = ev.papers_from_project(ids, library, passages)
        state["papers"] = ev.merge_papers(state.get("papers") or [], found)
        unreadable = len(ids) - len(found)
        note = f" {unreadable} could not be read yet (still processing or no text)." if unreadable else ""
        return f"{len(found)} of your project's paper(s) will be used and cited.{note}"

    def _step_select(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any]) -> str:
        length = (state.get("settings") or {}).get("length") or "full"
        # A project paper may have been read by a library search rather than the project step.
        own_ids = set((state.get("project_papers") or {}).get("document_ids") or [])
        for paper in state.get("papers") or []:
            if paper["document_id"] in own_ids:
                paper["from_project"] = True
        papers = ev.select_papers(state.get("papers") or [], MAX_PAPERS.get(length, 16))
        if len(papers) < MIN_PAPERS:
            raise ResearchInputValidationError(
                f"Only {len(papers)} relevant paper(s) were found for this gap; at least {MIN_PAPERS} are needed. "
                "Add papers on this topic to the project (pick them in the research chat), then resume."
            )
        ev.assign_citation_keys(papers)

        # Real bibliographic metadata (DOI etc.) from the library documents table.
        library = self.repo.get_library_documents([p["document_id"] for p in papers])
        style = ms.get("citation_style") or "IEEE"
        records = []
        for number, paper in enumerate(papers, start=1):
            doc = library.get(paper["document_id"]) or {}
            meta = {
                "title": doc.get("title") or paper["title"],
                "authors": doc.get("authors") or paper.get("authors") or [],
                "published_date": doc.get("published_date") or paper.get("published_date"),
                "year": (doc.get("published_date") or paper.get("published_date") or "")[:4] or None,
                "venue": doc.get("source_name") or paper.get("source_name"),
                "arxiv_id": _arxiv_id(doc),
                "library_document_id": paper["document_id"],
            }
            missing = [f for f, ok in (("authors", meta["authors"]), ("year", meta["year"]), ("doi", doc.get("doi"))) if not ok]
            records.append(
                {
                    "paper_id": paper["document_id"],
                    "citation_key": paper["citation_key"],
                    "citation_style": style,
                    "bibliographic_metadata": meta,
                    "source_url": doc.get("source_url") or paper.get("source_url"),
                    "doi": doc.get("doi"),
                    "verification_status": "content_inspected",
                    "reference_number": number,
                    "missing_fields": missing,
                    "formatted_reference": format_citation_entry(
                        meta=meta, style=style, number=number, doi=doc.get("doi"),
                        source_url=doc.get("source_url") or paper.get("source_url"),
                    ),
                }
            )
        self.repo.upsert_citations(owner_id, ms["id"], records, replace_all=True)
        state["papers"] = papers

        # Insert one fact-card step per batch of papers, right after "select".
        batches = [papers[i : i + ev.PAPERS_PER_CARD_BATCH] for i in range(0, len(papers), ev.PAPERS_PER_CARD_BATCH)]
        card_steps = [
            _step(
                f"cards:{i}",
                "cards",
                f"Take notes from papers {i * ev.PAPERS_PER_CARD_BATCH + 1}-{i * ev.PAPERS_PER_CARD_BATCH + len(batch)}",
                document_ids=[p["document_id"] for p in batch],
            )
            for i, batch in enumerate(batches)
        ]
        steps = state["steps"]
        at = next(i for i, s in enumerate(steps) if s["id"] == "select") + 1
        state["steps"] = [*steps[:at], *card_steps, *[s for s in steps[at:] if s["kind"] != "cards"]]
        note = " Fewer than 6 papers: the related-work section will be thin." if len(papers) < 6 else ""
        own = sum(1 for p in papers if p.get("from_project"))
        own_note = f" ({own} from your project)" if own else ""
        return f"{len(papers)} paper(s){own_note} selected and added to the reference list.{note}"

    def _step_cards(self, ms: dict[str, Any], state: dict[str, Any], step: dict[str, Any]) -> str:
        by_id = {p["document_id"]: p for p in state.get("papers") or []}
        batch = [by_id[d] for d in step.get("document_ids") or [] if d in by_id]
        gap = (ms.get("evidence_snapshot") or {}).get("gap") or {}
        # Replace cards from an earlier attempt of this same batch.
        kept = [c for c in state.get("cards") or [] if c["document_id"] not in set(step.get("document_ids") or [])]
        batch_index = int(step["id"].split(":")[1])
        cards, stats = ev.extract_fact_cards(self.llm, gap, batch, start_index=1000 * batch_index)  # type: ignore[arg-type]
        state["cards"] = kept + cards
        if all(s["status"] == "done" or s["id"] == step["id"] for s in state["steps"] if s["kind"] == "cards"):
            # Every batch has notes now: drop the raw passages, they are never shown to writers.
            for paper in state.get("papers") or []:
                paper.pop("passages", None)
                paper.pop("abstract", None)
        dropped = f", {stats['dropped_copied']} dropped for copying the source" if stats["dropped_copied"] else ""
        return f"{stats['kept']} note(s) taken{dropped}."

    def _step_visuals(self, ms: dict[str, Any], state: dict[str, Any], step: dict[str, Any]) -> str:
        snapshot = ms.get("evidence_snapshot") or {}
        gap = snapshot.get("gap") or {}
        papers = state.get("papers") or []
        cards = state.get("cards") or []
        try:
            if step.get("which") == "design":
                made, skipped = vis.plan_design_visuals(
                    self.llm,  # type: ignore[arg-type]
                    gap_text=_format_gap(gap),
                    development_text=_format_development(snapshot.get("development") or {}),
                    cards=cards,
                    papers=papers,
                    author_note=(state.get("settings") or {}).get("author_note") or "",
                )
            else:
                made, skipped = vis.plan_context_visuals(
                    self.llm,  # type: ignore[arg-type]
                    gap_text=_format_gap(gap), gap_title=gap.get("title") or "", cards=cards, papers=papers,
                )
        except Exception as exc:  # noqa: BLE001 - figures are optional: never block the paper on them
            if int(step.get("attempts") or 0) >= MAX_STEP_ATTEMPTS:
                return f"Skipped after {MAX_STEP_ATTEMPTS} attempts ({str(exc)[:120]})."
            raise
        state["visuals"] = vis.merge_visuals(state.get("visuals") or [], made)
        names = ", ".join(vis.label(v) for v in state["visuals"] if v["key"] in {m["key"] for m in made})
        note = f" Not usable: {', '.join(skipped)}." if skipped else ""
        return f"Prepared {names or 'nothing'}.{note}"

    def _step_place(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any]) -> str:
        visuals = state.get("visuals") or []
        placed = 0
        for section in self.repo.list_sections(owner_id, ms["id"]):
            mine = vis.section_visuals(visuals, section["section_type"])
            if not mine or not (section.get("content") or "").strip():
                continue
            content = vis.ensure_markers(section["content"], mine)
            if content != section["content"]:
                self.repo.update_section(owner_id, ms["id"], section["section_id"],
                                         {"content": content, "status": "review_required"}, actor="ai_writer")
            placed += len(mine)
        return f"{placed} figure(s) and table(s) placed; regenerate a section to have its text discuss them."

    def _draft_section(
        self, owner_id: str, ms: dict[str, Any], state: dict[str, Any], section_type: str, *, instruction: str = ""
    ) -> dict[str, Any]:
        sections = self.repo.list_sections(owner_id, ms["id"])
        section = next((s for s in sections if s["section_type"] == section_type), None)
        if section is None:
            raise ResearchInputValidationError(f"The outline has no '{section_type}' section.")
        settings = state.get("settings") or {}
        length = settings.get("length") or "full"
        snapshot = ms.get("evidence_snapshot") or {}
        earlier = [s for s in sections if s["sort_order"] < section["sort_order"] and s["section_type"] != "abstract"]
        visuals = state.get("visuals") or []
        draft = write_section(
            self.llm,  # type: ignore[arg-type]
            section=section,
            outline=sections,
            gap=snapshot.get("gap") or {},
            development=snapshot.get("development") or {},
            papers=state.get("papers") or [],
            cards=select_cards(state.get("cards") or [], section_type, MAX_CARDS_PER_SECTION.get(length, 26)),
            earlier_sections=earlier,
            length=length,
            author_note=settings.get("author_note") or "",
            extra_instruction=instruction,
            visuals_block=vis.visuals_prompt_block(visuals, section_type),
            equation_start=1 + sum(count_display_equations(s.get("content") or "") for s in earlier),
        )
        mine = vis.section_visuals(visuals, section_type)
        draft["content"] = vis.ensure_markers(draft["content"], mine)
        return draft | {"section_id": section["section_id"]}

    def _step_section(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any], step: dict[str, Any]) -> str:
        draft = self._draft_section(owner_id, ms, state, step["section_type"])
        self.repo.update_section(
            owner_id,
            ms["id"],
            draft["section_id"],
            {
                "content": draft["content"],
                "status": "review_required",
                "ai_generated": True,
                "citation_references": draft["citation_keys"],
                "generation_metadata": draft["generation_metadata"],
            },
            actor="ai_writer",
        )
        meta = draft["generation_metadata"]
        return f"{meta['words']} words, {len(draft['citation_keys'])} source(s) cited."

    def _step_front(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any]) -> str:
        sections = self.repo.list_sections(owner_id, ms["id"])
        gap = (ms.get("evidence_snapshot") or {}).get("gap") or {}
        front = write_front_matter(self.llm, gap=gap, sections=sections, citation_style=ms.get("citation_style") or "IEEE")  # type: ignore[arg-type]
        abstract_sec = next((s for s in sections if s["section_type"] == "abstract"), None)
        if abstract_sec is not None:
            self.repo.update_section(
                owner_id, ms["id"], abstract_sec["section_id"],
                {"content": front["abstract"], "status": "review_required", "ai_generated": True,
                 "generation_metadata": front["generation_metadata"] | {"mode": "gap_paper_writer"}},
                actor="ai_writer",
            )
        self.repo.update_manuscript(owner_id, ms["id"], {"title": front["title"], "abstract": front["abstract"]})
        state["keywords"] = front["keywords"]
        return f"Title: “{front['title']}”."

    def _step_finalize(self, owner_id: str, ms: dict[str, Any], state: dict[str, Any]) -> str:
        sections = self.repo.list_sections(owner_id, ms["id"])
        citations = self.repo.list_citations(owner_id, ms["id"])
        manuscript = self.repo.get_manuscript(owner_id, ms["id"]) or ms
        # Number references in order of first citation (IEEE) and record cited / uncited sources.
        report = CitationManagerService().validate_citations(
            owner_id=owner_id, manuscript=manuscript, sections=sections, citations=citations,
            citation_style=None, renumber_ieee=True, verified_dois={}, inspected_paper_ids=[], repo=self.repo,
        )
        cited = set(report["cited_keys"])
        refs = [c for c in report["citations"] if c["citation_key"] in cited]
        refs.sort(key=lambda c: report["cited_keys"].index(c["citation_key"]))
        ref_sec = next((s for s in sections if s["section_type"] == "references"), None)
        if ref_sec is not None:
            self.repo.update_section(
                owner_id, ms["id"], ref_sec["section_id"],
                {"content": "\n\n".join(c["formatted_reference"] for c in refs), "status": "review_required",
                 "ai_generated": False, "citation_references": [c["citation_key"] for c in refs]},
                actor="ai_writer",
            )
        state["citation_summary"] = {
            "cited": len(cited), "uncited": len(report["uncited_keys"]), "unresolved": report["unresolved_keys"],
        }
        manuscript = self.repo.update_manuscript(owner_id, ms["id"], {"status": "review_required"}) or manuscript
        manuscript = {**manuscript, "generation_state": {**state, "status": "completed"}}
        self.versioning.create_snapshot(
            owner_id=owner_id,
            manuscript=manuscript,
            sections=self.repo.list_sections(owner_id, ms["id"]),
            citations=self.repo.list_citations(owner_id, ms["id"]),
            artifacts=self.repo.list_manuscript_artifacts(owner_id, ms["id"]),
            change_summary="Research proposal generated from verified research gap",
            created_by=owner_id,
        )
        return f"{len(cited)} source(s) cited; draft saved as a version for review."

    # ---- persistence helpers ----

    @staticmethod
    def _log(state: dict[str, Any], message: str) -> None:
        log = list(state.get("log") or [])
        log.append({"at": _now(), "message": message[:400]})
        state["log"] = log[-60:]

    def _save(
        self, owner_id: str, manuscript_id: str, state: dict[str, Any], *, ran: str | None, release: bool = True
    ) -> dict[str, Any]:
        if release:
            state["lease_until"] = None
        state["updated_at"] = _now()
        ms = self.repo.update_manuscript(owner_id, manuscript_id, {"generation_state": state})
        return {"manuscript": ms, "state": state, "ran": ran, "busy": False}
