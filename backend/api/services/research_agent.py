"""Project-scoped capability wiring for the research-core agent."""

from __future__ import annotations

from typing import Any

from adapters.persistence.postgres_chat import PostgresResearchChatRepository
from research_core.agents.registry import ResearchTool, ResearchToolRegistry
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.retrieval import AnalysisRetrievalService

from api.services.quick_tools import _services


def build_project_agent(*, owner_id: str, project: dict[str, Any], scope: str,
                        selected_paper_ids: list[str], web_search_enabled: bool = False,
                        checkpointer: Any | None = None):
    chat_repository = PostgresResearchChatRepository()
    papers = chat_repository.list_paper_records(project["id"])
    available = {paper["id"]: paper for paper in papers}
    selected = set(selected_paper_ids)
    if selected - available.keys():
        raise ResearchInputValidationError("One or more selected papers are not in this project")
    if scope == "selected" and not selected:
        raise ResearchInputValidationError("Select at least one project paper for selected-paper scope")
    allowed_ids = selected if scope == "selected" else set(available)

    research_repository, paper_service, gap_service, comparison_service, workflow = _services()
    retrieval = AnalysisRetrievalService(research_repository)

    def scoped_paper(paper_id: str):
        if paper_id not in allowed_ids:
            raise AnalysisNotFoundError("Paper is not available in the current project scope")
        paper = available.get(paper_id)
        if not paper:
            raise AnalysisNotFoundError("Project paper was not found")
        return paper

    def get_project_context():
        return {
            "project_id": project["external_id"],
            "project_name": project["name"],
            "scope": scope,
            "papers": [{"paper_id": p["id"], "filename": p["filename"], "status": p["status"], "analysis_id": p["analysis_id"]} for p in papers if p["id"] in allowed_ids],
        }

    def list_project_papers():
        return get_project_context()["papers"]

    def analyze_paper(paper_id: str):
        paper = scoped_paper(paper_id)
        result = paper_service.analyze(paper["file_path"])
        chat_repository.attach_analysis(paper_id, result.metadata.analysis_id)
        chat_repository.attach_report(project["id"], result.metadata.analysis_id, "paper_analysis")
        return result.model_dump(mode="json")

    def analyze_and_discover_gaps(paper_id: str, configuration: dict[str, Any] | None = None):
        paper = scoped_paper(paper_id)
        result = workflow.analyze_and_discover_gaps(paper["file_path"], configuration)
        if result.paper_analysis_id:
            chat_repository.attach_analysis(paper_id, result.paper_analysis_id)
        if result.gap_report_id:
            chat_repository.attach_report(project["id"], result.gap_report_id, "research_gap")
        return result.model_dump(mode="json")

    def discover_gaps_for_saved_paper(analysis_id: str, configuration: dict[str, Any] | None = None):
        if not chat_repository.project_owns_analysis(project["id"], analysis_id):
            raise AnalysisNotFoundError("Paper analysis is not available in this project")
        result = workflow.discover_gaps_for_saved_paper(analysis_id, research_repository, configuration)
        chat_repository.attach_report(project["id"], result["gap_report_id"], "research_gap")
        return result

    def get_paper_analysis(analysis_id: str):
        if not chat_repository.project_owns_analysis(project["id"], analysis_id):
            raise AnalysisNotFoundError("Paper analysis is not available in this project")
        return retrieval.get_paper_analysis(analysis_id)

    def get_research_gap_report(report_id: str):
        if not chat_repository.project_owns_report(project["id"], report_id):
            raise AnalysisNotFoundError("Research-gap report is not available in this project")
        return retrieval.get_research_gap_report(report_id)

    def compare_research_papers(paper_ids: list[str]):
        if len(set(paper_ids)) < 2:
            raise ResearchInputValidationError("Select at least two distinct project papers")
        analyses = []
        for paper_id in paper_ids:
            paper = scoped_paper(paper_id)
            analysis = paper_service.analyze(paper["file_path"])
            chat_repository.attach_analysis(paper_id, analysis.metadata.analysis_id)
            chat_repository.attach_report(project["id"], analysis.metadata.analysis_id, "paper_analysis")
            analyses.append(analysis.model_dump(mode="json"))
        result = comparison_service.compare(analyses)
        chat_repository.attach_report(project["id"], result.metadata.analysis_id, "comparison")
        return result.model_dump(mode="json")

    def get_comparison_report(comparison_id: str):
        if not chat_repository.project_owns_report(project["id"], comparison_id):
            raise AnalysisNotFoundError("Comparison report is not available in this project")
        return retrieval.get_comparison_report(comparison_id)

    def save_research_note(content: str, title: str = "Research note", paper_id: str | None = None):
        if paper_id:
            scoped_paper(paper_id)
        return chat_repository.save_note(owner_id, project["id"], content, title=title, paper_id=paper_id)

    def get_research_notes():
        return chat_repository.get_notes(owner_id, project["id"])

    toolset = [
        ResearchTool("get_project_context", "List project scope and available project papers", get_project_context),
        ResearchTool("list_project_papers", "List papers in the authorized current scope", list_project_papers),
        ResearchTool("analyze_paper", "Analyze a project paper by paper_id", analyze_paper),
        ResearchTool("analyze_and_discover_gaps", "Analyze a project paper and discover its gaps by paper_id", analyze_and_discover_gaps),
        ResearchTool("discover_gaps_for_saved_paper", "Discover gaps from an owned analysis_id without reanalyzing the PDF", discover_gaps_for_saved_paper),
        ResearchTool("get_paper_analysis", "Retrieve an analysis_id belonging to this project", get_paper_analysis),
        ResearchTool("get_research_gap_report", "Retrieve an owned research gap report by report_id", get_research_gap_report),
        ResearchTool("compare_research_papers", "Compare two or more project paper_ids", compare_research_papers),
        ResearchTool("get_comparison_report", "Retrieve an owned comparison report by comparison_id", get_comparison_report),
        ResearchTool("save_research_note", "Save a note to the current project, optionally with paper_id", save_research_note),
        ResearchTool("get_research_notes", "List saved notes for the current project", get_research_notes),
    ]
    # Web search is intentionally absent until an approved server-side search
    # provider is configured. A client flag alone cannot enable external access.
    from research_core.agents.graph import create_research_agent
    from research_core.agents.runtime import ResearchAgentRuntime
    graph = create_research_agent(paper_service.provider, ResearchToolRegistry(toolset), max_iterations=5, checkpointer=checkpointer)
    return ResearchAgentRuntime(graph), chat_repository, get_project_context()
