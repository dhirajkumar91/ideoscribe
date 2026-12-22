"""Project-scoped capability wiring for the research-core agent."""

from __future__ import annotations

from typing import Any

from adapters.persistence.postgres_chat import PostgresResearchChatRepository
from research_core.agents.registry import ResearchTool, ResearchToolRegistry
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.retrieval import AnalysisRetrievalService
from research_core.services.web_search import WebSearchError, WebSearchService, web_search_is_configured

from api.services.quick_tools import _services


def _build_web_search_tool(*, cancel_event: Any | None = None) -> ResearchTool:
    service = WebSearchService()

    def web_search(query: str, max_results: int = 5):
        if not isinstance(query, str) or not query.strip():
            raise WebSearchError(
                "Missing or empty required argument: query",
                category="invalid_query",
                retryable=True,
            )
        from research_core.services.search_orchestrator import ResearchSearchOrchestrator

        orch = ResearchSearchOrchestrator()
        if orch.exa.is_configured or orch.brave.is_configured:
            if cancel_event is not None and cancel_event.is_set():
                raise WebSearchError("Search cancelled by user.", category="cancelled", retryable=False)
            resp = orch.search(query, mode="standard", include_academic=True)
            items = [
                {
                    "title": r.title,
                    "url": r.url,
                    "domain": r.domain,
                    "snippet": r.snippet or (r.content[:400] if r.content else ""),
                    "published_date": r.published_at.isoformat() if r.published_at else None,
                    "providers": r.providers_found_by,
                }
                for r in resp.results[: max(1, min(int(max_results or 5), 10))]
            ]
            if not items and resp.errors:
                raise WebSearchError(
                    "; ".join(f"{k}: {v}" for k, v in resp.errors.items()),
                    category="provider_unavailable",
                    retryable=True,
                )
            return {
                "success": True,
                "query": query.strip(),
                "provider": ",".join(resp.providers_invoked) or "search_orchestrator",
                "result_count": len(items),
                "results": items,
            }
        return service.search(query, max_results=max_results, cancel_event=cancel_event)

    return ResearchTool(
        "web_search",
        "Search external websites for current information, academic papers, and documentation relevant to the user's question.",
        web_search,
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The exact natural-language search query to execute.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of search results to return (1 to 8).",
                },
            },
            "required": ["query"],
        },
    )


def build_general_agent(
    *,
    web_search_enabled: bool = False,
    checkpointer: Any | None = None,
    cancel_event: Any | None = None,
    provider: Any | None = None,
    role: str = "research_supervisor",
):
    """Build an agent with general instructions and optional web search, routed via RoleBasedModelRouter."""
    from research_core.agents.graph import create_research_agent
    from research_core.agents.runtime import ResearchAgentRuntime
    from research_core.providers.llm.model_router import RoleBasedModelRouter
    from research_core.providers.llm.registry import get_provider_registry

    selected_provider = provider
    if selected_provider is None:
        selected_provider = RoleBasedModelRouter(get_provider_registry()).select(
            role=role,
            requires_structured_output=True,
            requires_tool_calling=bool(web_search_enabled and web_search_is_configured()),
            requires_streaming=True,
        ).provider
    toolset: list[ResearchTool] = []
    if web_search_enabled and web_search_is_configured():
        toolset.append(_build_web_search_tool(cancel_event=cancel_event))
    max_iterations = 4 if toolset else 1
    graph = create_research_agent(
        selected_provider,
        ResearchToolRegistry(toolset),
        max_iterations=max_iterations,
        checkpointer=checkpointer,
    )
    return ResearchAgentRuntime(graph)


def _select_tools_for_intent(toolset: list[ResearchTool], intent_message: str | None) -> list[ResearchTool]:
    """Filter unused domain tools from the prompt when research intent is focused."""
    if not intent_message or not intent_message.strip():
        return toolset
    text = intent_message.lower()
    core_names = {
        "get_project_context",
        "list_project_papers",
        "analyze_paper",
        "analyze_and_discover_gaps",
        "discover_gaps_for_saved_paper",
        "get_paper_analysis",
        "get_research_gap_report",
        "compare_research_papers",
        "get_comparison_report",
        "save_research_note",
        "get_research_notes",
        "list_project_research_gaps",
        "get_research_gap_details",
        "web_search",
    }
    group_keywords: list[tuple[tuple[str, ...], set[str]]] = [
        (
            ("compare", "analy", "paper", "pdf", "note", "cross"),
            core_names,
        ),
        (
            ("gap", "verify", "split", "hypothes", "solution", "methodolog"),
            {
                "verify_gap_with_mode",
                "propose_gap_revision",
                "propose_gap_split_plan",
                "verify_research_gap",
                "propose_hypotheses_for_gap",
                "propose_solution_designs",
                "build_methodology_for_approved_solution",
            },
        ),
        (
            ("architecture", "model", "layer", "tensor", "pytorch", "tensorflow", "jax"),
            {"list_architecture_components", "propose_model_architectures", "validate_model_architecture", "compare_model_architectures"},
        ),
        (
            ("code", "implement", "script", "source", "repair"),
            {"generate_model_code", "validate_generated_code", "read_code_file", "edit_code_file", "repair_generated_code", "create_code_version"},
        ),
        (
            ("execut", "run ", "train", "sandbox", "job", "artifact"),
            {"prepare_model_execution", "submit_model_execution", "get_execution_status", "get_execution_logs", "list_execution_artifacts", "cancel_model_execution"},
        ),
        (
            ("experiment", "lineage", "reproduc", "metric"),
            {"create_experiment", "start_experiment_run", "log_experiment_metrics", "compare_experiments", "get_experiment_lineage", "get_reproducibility_manifest"},
        ),
        (
            ("evaluat", "statist", "p-value", "ablation", "error", "robustness", "optimiz", "hyperparam", "speaker"),
            {"evaluate_experiment_run", "get_evaluation_results", "compare_model_evaluations", "run_statistical_analysis", "create_ablation_study", "get_error_analysis", "create_robustness_evaluation", "propose_optimization", "create_optimization_study", "get_optimization_status", "generate_evaluation_report"},
        ),
        (
            ("manuscript", "latex", "paper draft", "citation", "claim", "export", "outline", "abstract", "section"),
            {"create_manuscript", "retrieve_manuscript_evidence", "generate_manuscript_outline", "generate_manuscript_section", "revise_manuscript_section", "validate_manuscript_citations", "validate_manuscript_claims", "generate_manuscript_figure_or_table", "compare_manuscript_versions", "prepare_manuscript_export"},
        ),
    ]
    selected_names = set(core_names)
    matched_any = False
    for keywords, names in group_keywords:
        if any(kw in text for kw in keywords):
            selected_names.update(names)
            matched_any = True
    if not matched_any:
        return toolset
    return [tool for tool in toolset if tool.name in selected_names]


def build_project_agent(*, owner_id: str, project: dict[str, Any], scope: str,
                        selected_paper_ids: list[str], web_search_enabled: bool = False,
                        checkpointer: Any | None = None, cancel_event: Any | None = None,
                        active_gap: dict[str, Any] | None = None,
                        intent_message: str | None = None,
                        provider: Any | None = None,
                        role: str = "research_supervisor"):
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
        ctx = {
            "project_id": project["external_id"],
            "project_name": project["name"],
            "scope": scope,
            "papers": [{"paper_id": p["id"], "filename": p["filename"], "status": p["status"], "analysis_id": p["analysis_id"]} for p in papers if p["id"] in allowed_ids],
        }
        if active_gap is not None:
            ctx["active_gap"] = active_gap
        return ctx

    def list_project_papers():
        return get_project_context()["papers"]

    def analyze_paper(paper_id: str):
        paper = scoped_paper(paper_id)
        if paper.get("analysis_id"):
            try:
                return retrieval.get_paper_analysis(paper["analysis_id"])
            except AnalysisNotFoundError:
                pass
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
            analysis_data = None
            if paper.get("analysis_id"):
                try:
                    analysis_data = retrieval.get_paper_analysis(paper["analysis_id"])
                except AnalysisNotFoundError:
                    pass
            if analysis_data is None:
                analysis = paper_service.analyze(paper["file_path"])
                analysis_data = analysis.model_dump(mode="json")
                chat_repository.attach_analysis(paper_id, analysis.metadata.analysis_id)
                chat_repository.attach_report(project["id"], analysis.metadata.analysis_id, "paper_analysis")
            analyses.append(analysis_data)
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

    from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
    from research_core.ownership import OwnershipContext
    from research_core.schemas.lifecycle import GapVerificationReportData, HypothesisData, SolutionDesignData
    from research_core.services.gap_verification import GapVerificationService
    from research_core.services.hypothesis import HypothesisService
    from research_core.services.methodology import MethodologyService
    from research_core.services.solution_design import SolutionDesignService

    lifecycle_repo = PostgresLifecycleRepository()
    project_ownership = OwnershipContext(
        owner_id=owner_id,
        project_id=project["id"],
        scope="selected" if scope == "selected" else "project",
        authorized_paper_ids=tuple(sorted(allowed_ids)),
    )

    from adapters.persistence.postgres_gap_investigation import PostgresGapInvestigationRepository
    from research_core.services.gap_investigation.service import GapInvestigationService

    gap_inv_repo = PostgresGapInvestigationRepository()
    gap_inv_service = GapInvestigationService(repository=gap_inv_repo, provider=paper_service.provider)

    def list_project_research_gaps(status_filter: str | None = None):
        return gap_inv_repo.list_project_gaps(owner_id, project["id"], status_filter=status_filter)

    def get_research_gap_details(gap_id: str):
        detail = gap_inv_repo.get_gap_detail(owner_id, gap_id)
        if detail["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Research gap is not in this project")
        return detail

    def verify_gap_with_mode(gap_id: str, mode: str = "combined", search_queries: list[str] | None = None):
        detail = gap_inv_repo.get_gap_detail(owner_id, gap_id)
        if detail["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Research gap is not in this project")
        return gap_inv_service.run_verification(owner_id, gap_id, mode=mode, search_queries=search_queries)

    def propose_gap_revision(gap_id: str, instruction: str = "", rationale: str = ""):
        detail = gap_inv_repo.get_gap_detail(owner_id, gap_id)
        if detail["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Research gap is not in this project")
        return gap_inv_service.propose_edit(owner_id, gap_id, use_llm=True, instruction=instruction, rationale=rationale)

    def propose_gap_split_plan(gap_id: str, rationale: str = ""):
        detail = gap_inv_repo.get_gap_detail(owner_id, gap_id)
        if detail["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Research gap is not in this project")
        return gap_inv_service.propose_split(owner_id, gap_id, use_llm=True, rationale=rationale)

    def verify_research_gap(gap_id: str, gap_title: str, gap_description: str, source_gap_report_id: str | None = None):
        service = GapVerificationService(paper_service.provider)
        report = service.verify(
            {
                "project_id": project["id"],
                "gap_id": gap_id,
                "gap_title": gap_title,
                "gap_description": gap_description,
                "source_gap_report_id": source_gap_report_id,
            },
            owner_id=owner_id,
            ownership_context=project_ownership,
        )
        return lifecycle_repo.save_verification_report(report)

    def propose_hypotheses_for_gap(source_gap_id: str, gap_title: str, gap_description: str, count: int = 2):
        verification = lifecycle_repo.get_latest_verification_report(owner_id, project["id"], source_gap_id)
        verification_model = GapVerificationReportData.model_validate(verification) if verification else None
        service = HypothesisService(paper_service.provider)
        proposed = service.generate_hypotheses(
            project_id=project["id"],
            owner_id=owner_id,
            source_gap_id=source_gap_id,
            gap_title=gap_title,
            gap_description=gap_description,
            verification_report=verification_model,
            count=count,
            ownership_context=project_ownership,
        )
        return {
            "status": "proposed_awaiting_researcher_approval",
            "items": [lifecycle_repo.save_hypothesis(item) for item in proposed],
        }

    def propose_solution_designs(hypothesis_id: str, domain_id: str = "general"):
        row = lifecycle_repo.get_hypothesis(owner_id, hypothesis_id)
        if not row or row["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Hypothesis is not available in this project")
        hypothesis = HypothesisData.model_validate(row)
        service = SolutionDesignService(paper_service.provider)
        proposed = service.generate_solutions(
            hypothesis,
            domain_id=domain_id,
            ownership_context=project_ownership,
        )
        return {
            "status": "proposed_awaiting_researcher_approval",
            "items": [lifecycle_repo.save_solution_design(item) for item in proposed],
        }

    def build_methodology_for_approved_solution(solution_design_id: str):
        row = lifecycle_repo.get_solution_design(owner_id, solution_design_id)
        if not row or row["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Solution design is not available in this project")
        solution = SolutionDesignData.model_validate(row)
        service = MethodologyService(paper_service.provider)
        built = service.generate_methodology(solution, ownership_context=project_ownership)
        return lifecycle_repo.save_or_replace_methodology(built)

    from adapters.persistence.postgres_model_design import PostgresModelDesignRepository
    from research_core.services.model_management import (
        ModelDesignService,
        create_default_component_registry,
    )

    model_repo = PostgresModelDesignRepository()
    model_service = ModelDesignService(model_repo, provider=paper_service.provider)
    component_registry = create_default_component_registry()

    def list_architecture_components(category: str | None = None):
        return {
            "categories": component_registry.categories(),
            "items": component_registry.list_all(category=category),
        }

    def propose_model_architectures(
        solution_design_id: str,
        methodology_id: str | None = None,
        dataset_version_id: str | None = None,
        domain_id: str = "general",
        framework: str = "pytorch",
    ):
        row = model_repo.get_solution_design(owner_id, solution_design_id)
        if not row or row["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Solution design is not available in this project")
        candidates = model_service.generate_candidates(
            owner_id=owner_id,
            solution_id=solution_design_id,
            methodology_id=methodology_id,
            dataset_version_id=dataset_version_id,
            domain_id=domain_id,
            framework=framework,
        )
        return {"status": "proposed_awaiting_researcher_approval", "items": candidates}

    def validate_model_architecture(model_design_id: str):
        design = model_service.get_model_design(owner_id=owner_id, model_design_id=model_design_id)
        if design["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Model design is not available in this project")
        return model_service.validate_model_design(owner_id=owner_id, model_design_id=model_design_id)

    def compare_model_architectures(model_design_id: str, other_model_design_ids: list[str]):
        design = model_service.get_model_design(owner_id=owner_id, model_design_id=model_design_id)
        if design["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Model design is not available in this project")
        return model_service.compare_model_designs(
            owner_id=owner_id,
            primary_design_id=model_design_id,
            other_design_ids=other_model_design_ids,
        )

    from adapters.persistence.postgres_code_workspace import PostgresCodeWorkspaceRepository
    from research_core.services.code_generation import CodeGenerationService

    def _code_repo():
        return PostgresCodeWorkspaceRepository()

    def _code_service():
        return CodeGenerationService(_code_repo(), provider=paper_service.provider)

    def generate_research_code(
        model_design_id: str,
        project_name: str | None = None,
        dataset_split_id: str | None = None,
    ):
        design = _code_repo().get_model_design(owner_id, model_design_id)
        if not design or design["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Model design is not available in this project")
        return _code_service().generate_from_approved_model(
            owner_id=owner_id,
            model_design_id=model_design_id,
            project_name=project_name,
            dataset_split_id=dataset_split_id,
        )

    def validate_research_code(code_project_id: str):
        svc = _code_service()
        cp = svc.get_code_project(owner_id=owner_id, code_project_id=code_project_id)
        if cp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Code project is not available in this project")
        return svc.validate_project(owner_id=owner_id, code_project_id=code_project_id)

    def propose_code_repair(code_project_id: str):
        svc = _code_service()
        cp = svc.get_code_project(owner_id=owner_id, code_project_id=code_project_id)
        if cp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Code project is not available in this project")
        return svc.propose_repair(owner_id=owner_id, code_project_id=code_project_id)

    def _exec_repo():
        from adapters.persistence.postgres_execution import PostgresExecutionRepository

        return PostgresExecutionRepository()

    def _exec_manager():
        from execution.jobs import ExecutionJobManager

        return ExecutionJobManager(repository=_exec_repo())

    def preflight_model_execution(
        code_project_id: str,
        environment_id: str,
        dataset_split_id: str,
        entry_point: str = "src/training/trainer.py",
        gpu_requested: bool = False,
        gpu_confirmed: bool = False,
    ):
        from execution.jobs import validate_execution_eligibility
        from research_core.schemas.execution import ExecutionRequestConfig

        manager = _exec_manager()
        req = ExecutionRequestConfig(
            environment_id=environment_id,
            dataset_split_id=dataset_split_id,
            entry_point=entry_point,
            gpu_requested=gpu_requested,
            gpu_confirmed=gpu_confirmed,
        )
        res = validate_execution_eligibility(
            repo=manager._repo,
            owner_id=owner_id,
            code_project_id=code_project_id,
            request=req,
            executor=manager._executor,
            expected_project_id=project["id"],
        )
        return {
            "eligible": True,
            "code_project_id": res["code_project"]["id"],
            "capabilities": res["capabilities"],
            "provenance": res["provenance"],
        }

    def submit_model_execution(
        code_project_id: str,
        environment_id: str,
        dataset_split_id: str,
        entry_point: str = "src/training/trainer.py",
        batch_size: int = 32,
        epoch_limit: int = 5,
        seed: int = 42,
        gpu_requested: bool = False,
        gpu_confirmed: bool = False,
    ):
        from research_core.schemas.execution import ExecutionRequestConfig

        manager = _exec_manager()
        cp = manager._repo.get_code_project(owner_id, code_project_id)
        if not cp or cp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Code project is not available in this project")
        req = ExecutionRequestConfig(
            environment_id=environment_id,
            dataset_split_id=dataset_split_id,
            entry_point=entry_point,
            batch_size=batch_size,
            epoch_limit=epoch_limit,
            seed=seed,
            gpu_requested=gpu_requested,
            gpu_confirmed=gpu_confirmed,
        )
        return manager.submit_job(owner_id=owner_id, code_project_id=code_project_id, request=req)

    def get_execution_status(execution_id: str):
        manager = _exec_manager()
        job = manager.get_job(owner_id, execution_id)
        if job["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Execution job is not available in this project")
        return {
            "job": job,
            "logs": manager.list_logs(owner_id, execution_id, after_seq=0, limit=50),
            "artifacts": manager.list_artifacts(owner_id, execution_id),
        }

    def cancel_model_execution(execution_id: str, reason: str = "Cancelled via research agent"):
        manager = _exec_manager()
        job = manager.get_job(owner_id, execution_id)
        if job["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Execution job is not available in this project")
        return manager.cancel_job(owner_id, execution_id, reason=reason)

    def _exp_registry():
        from adapters.persistence.postgres_execution import PostgresExecutionRepository
        from adapters.persistence.postgres_experiment_tracking import PostgresExperimentTrackingRepository
        from execution.jobs import ExecutionJobManager
        from research_core.services.experiment_tracking import ExperimentRegistry

        repo = PostgresExperimentTrackingRepository()
        exec_mgr = ExecutionJobManager(repository=PostgresExecutionRepository(session_factory=repo._session_factory))
        return ExperimentRegistry(repo, execution_manager=exec_mgr)

    def create_experiment(
        name: str,
        research_objective: str,
        configuration: dict[str, Any],
        description: str = "",
        change_summary: str = "Initial experiment configuration",
    ):
        from research_core.schemas.experiment_tracking import ExperimentCreateInput

        payload = ExperimentCreateInput(
            name=name,
            description=description,
            research_objective=research_objective,
            configuration=configuration,
            change_summary=change_summary,
        )
        return _exp_registry().experiments.create_experiment(
            owner_id=owner_id,
            project_id=project["id"],
            payload=payload,
        )

    def get_experiment(experiment_id: str):
        exp = _exp_registry().experiments.get_experiment(owner_id, experiment_id)
        if exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        return exp

    def list_experiments():
        return {"project_id": project["id"], "experiments": _exp_registry().experiments.list_experiments(owner_id, project["id"])}

    def create_experiment_configuration(
        experiment_id: str,
        configuration: dict[str, Any],
        change_summary: str,
        parent_version_id: str | None = None,
    ):
        from research_core.schemas.experiment_tracking import ConfigVersionCreateInput

        reg = _exp_registry()
        exp = reg.experiments.get_experiment(owner_id, experiment_id)
        if exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        payload = ConfigVersionCreateInput(
            configuration=configuration,
            parent_version_id=parent_version_id,
            change_summary=change_summary,
        )
        return reg.experiments.create_configuration_version(
            owner_id=owner_id,
            experiment_id=experiment_id,
            payload=payload,
        )

    def submit_experiment_run(
        experiment_id: str,
        approved_for_execution: bool = False,
        config_version_id: str | None = None,
        gpu_confirmed: bool = False,
        notes: str = "",
    ):
        from research_core.schemas.experiment_tracking import ExperimentRunSubmitInput

        reg = _exp_registry()
        exp = reg.experiments.get_experiment(owner_id, experiment_id)
        if exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        payload = ExperimentRunSubmitInput(
            config_version_id=config_version_id,
            approved_for_execution=approved_for_execution,
            gpu_confirmed=gpu_confirmed,
            notes=notes,
        )
        return reg.runs.submit_run(owner_id=owner_id, experiment_id=experiment_id, payload=payload)

    def get_experiment_run_status(run_id: str):
        run = _exp_registry().runs.get_run(owner_id, run_id)
        if run["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment run is not available in this project")
        return run

    def get_experiment_metrics(experiment_id: str, run_id: str | None = None):
        reg = _exp_registry()
        exp = reg.experiments.get_experiment(owner_id, experiment_id)
        if exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        if run_id:
            return reg.metrics.list_run_metrics(owner_id, run_id)
        return reg.metrics.list_experiment_metrics(owner_id, experiment_id)

    def get_experiment_reproducibility(run_id: str):
        reg = _exp_registry()
        run = reg.runs.get_run(owner_id, run_id)
        if run["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment run is not available in this project")
        return reg.runs.get_reproducibility(owner_id, run_id)

    def compare_experiments(experiment_ids: list[str] | None = None, run_ids: list[str] | None = None, metric_names: list[str] | None = None):
        from research_core.schemas.experiment_tracking import ExperimentCompareInput

        payload = ExperimentCompareInput(
            experiment_ids=list(experiment_ids or []),
            run_ids=list(run_ids or []),
            metric_names=list(metric_names or []),
        )
        return _exp_registry().experiments.compare_experiments(owner_id, payload)

    def _eval_registry():
        from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
        from adapters.persistence.postgres_execution import PostgresExecutionRepository
        from execution.jobs import ExecutionJobManager
        from research_core.services.evaluation import EvaluationRegistry

        repo = PostgresEvaluationRepository()
        exec_mgr = ExecutionJobManager(repository=PostgresExecutionRepository(session_factory=repo._session_factory))
        return EvaluationRegistry(repo, execution_manager=exec_mgr)

    def evaluate_experiment_run(
        run_id: str,
        task_type: str = "classification",
        domain_id: str = "general",
        split_name: str = "validation",
        selected_metrics: list[str] | None = None,
        allow_final_test_evaluation: bool = False,
        approved_for_evaluation: bool = True,
    ):
        from research_core.services.evaluation.schemas import EvaluationCreateInput

        reg = _eval_registry()
        run = reg.repository.get_run(owner_id, run_id)
        if not run or run["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment run is not available in this project")
        payload = EvaluationCreateInput(
            task_type=task_type,
            domain_id=domain_id,
            split_name=split_name,
            selected_metrics=list(selected_metrics or []),
            allow_final_test_evaluation=allow_final_test_evaluation,
            approved_for_evaluation=approved_for_evaluation,
        )
        return reg.evaluations.evaluate_run(owner_id=owner_id, run_id=run_id, payload=payload)

    def get_evaluation_results(evaluation_id: str):
        ev = _eval_registry().evaluations.get_evaluation(owner_id, evaluation_id)
        if ev["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Evaluation is not available in this project")
        return ev

    def compare_model_evaluations(evaluation_ids: list[str]):
        from research_core.services.evaluation.schemas import EvaluationCompareInput

        reg = _eval_registry()
        for eid in evaluation_ids:
            ev = reg.evaluations.get_evaluation(owner_id, eid)
            if ev["project_id"] != project["id"]:
                raise AnalysisNotFoundError("Evaluation is not available in this project")
        return reg.comparisons.compare(owner_id, EvaluationCompareInput(evaluation_ids=evaluation_ids))

    def run_statistical_analysis(
        candidate_evaluation_id: str,
        baseline_evaluation_id: str,
        metric_name: str,
        test_method: str | None = None,
        alpha: float = 0.05,
        multiple_testing_correction: str = "holm",
    ):
        from research_core.services.evaluation.schemas import StatisticalAnalysisInput

        reg = _eval_registry()
        cand = reg.evaluations.get_evaluation(owner_id, candidate_evaluation_id)
        if cand["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Evaluation is not available in this project")
        return reg.statistics.run_analysis(
            owner_id=owner_id,
            candidate_evaluation_id=candidate_evaluation_id,
            payload=StatisticalAnalysisInput(
                baseline_evaluation_id=baseline_evaluation_id,
                metric_name=metric_name,
                test_method=test_method,
                alpha=alpha,
                multiple_testing_correction=multiple_testing_correction,
            ),
        )

    def create_ablation_study(
        experiment_id: str,
        name: str,
        baseline_run_id: str,
        target_metric: str,
        variants: list[dict[str, Any]],
        approved_by_researcher: bool = False,
    ):
        from research_core.services.evaluation.schemas import AblationStudyCreateInput

        if not approved_by_researcher:
            return {
                "status": "awaiting_researcher_approval",
                "message": "Explicit researcher approval (approved_by_researcher=true) required before creating ablation studies.",
            }
        reg = _eval_registry()
        exp = reg.repository.get_experiment(owner_id, experiment_id)
        if not exp or exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        return reg.ablations.create_study(
            owner_id=owner_id,
            experiment_id=experiment_id,
            payload=AblationStudyCreateInput(
                name=name,
                baseline_run_id=baseline_run_id,
                target_metric=target_metric,
                variants=variants,
            ),
        )

    def get_error_analysis(evaluation_id: str, group_by_field: str | None = None):
        from research_core.services.evaluation.schemas import ErrorAnalysisInput

        reg = _eval_registry()
        ev = reg.evaluations.get_evaluation(owner_id, evaluation_id)
        if ev["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Evaluation is not available in this project")
        return reg.errors.analyze(
            owner_id=owner_id,
            evaluation_id=evaluation_id,
            payload=ErrorAnalysisInput(group_by_field=group_by_field),
        )

    def create_robustness_evaluation(
        run_id: str,
        evaluation_id: str,
        transformation_id: str,
        perturbed_predictions_artifact_id: str,
        domain_id: str = "general",
        severity_level: float = 0.2,
    ):
        from research_core.services.evaluation.schemas import RobustnessEvaluationInput

        reg = _eval_registry()
        run = reg.repository.get_run(owner_id, run_id)
        if not run or run["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Run is not available in this project")
        return reg.robustness.evaluate_robustness(
            owner_id=owner_id,
            run_id=run_id,
            payload=RobustnessEvaluationInput(
                evaluation_id=evaluation_id,
                domain_id=domain_id,
                transformation_id=transformation_id,
                severity_level=severity_level,
                perturbed_predictions_artifact_id=perturbed_predictions_artifact_id,
            ),
        )

    def propose_optimization(
        evaluation_id: str,
        category: str,
        title: str,
        proposed_change: dict[str, Any],
        expected_effect_hypothesis: str,
        reasoning: str,
        validation_plan: str,
    ):
        from research_core.services.evaluation.schemas import OptimizationProposalCreateInput

        reg = _eval_registry()
        ev = reg.evaluations.get_evaluation(owner_id, evaluation_id)
        if ev["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Evaluation is not available in this project")
        return reg.proposals.create_proposal(
            owner_id=owner_id,
            evaluation_id=evaluation_id,
            payload=OptimizationProposalCreateInput(
                category=category,
                title=title,
                proposed_change=proposed_change,
                expected_effect_hypothesis=expected_effect_hypothesis,
                reasoning=reasoning,
                validation_plan=validation_plan,
            ),
            origin="research_agent_hypothesis",
        )

    def create_optimization_study(
        experiment_id: str,
        name: str,
        objective_metric: str,
        search_space: list[dict[str, Any]],
        strategy: str = "random_search",
        direction: str = "maximize",
        trial_budget: int = 5,
    ):
        from research_core.services.evaluation.schemas import OptimizationStudyCreateInput

        reg = _eval_registry()
        exp = reg.repository.get_experiment(owner_id, experiment_id)
        if not exp or exp["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Experiment is not available in this project")
        # Plans trials in 'awaiting_approval' status only; never starts execution without explicit researcher approval.
        return reg.hpo.create_study(
            owner_id=owner_id,
            experiment_id=experiment_id,
            payload=OptimizationStudyCreateInput(
                name=name,
                strategy=strategy,
                objective_metric=objective_metric,
                direction=direction,
                search_space=search_space,
                trial_budget=trial_budget,
            ),
        )

    def get_optimization_status(study_id: str):
        study = _eval_registry().hpo.get_study(owner_id, study_id)
        if study["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Optimization study is not available in this project")
        return study

    def generate_evaluation_report(evaluation_id: str):
        reg = _eval_registry()
        ev = reg.evaluations.get_evaluation(owner_id, evaluation_id)
        if ev["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Evaluation is not available in this project")
        return reg.reports.build_and_save_report(owner_id, evaluation_id)

    def _manuscript_registry():
        from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
        from research_core.services.manuscript import ManuscriptRegistry

        return ManuscriptRegistry(PostgresManuscriptRepository(), llm_provider=paper_service.provider)

    def create_manuscript(
        title: str,
        research_area: str = "general",
        manuscript_type: str = "research_article",
        target_venue: str = "",
        citation_style: str = "IEEE",
    ):
        from research_core.services.manuscript.schemas import ManuscriptCreateInput

        return _manuscript_registry().create_manuscript(
            owner_id=owner_id,
            project_id=project["id"],
            payload=ManuscriptCreateInput(
                title=title,
                research_area=research_area,
                manuscript_type=manuscript_type,
                target_venue=target_venue,
                citation_style=citation_style,
            ),
        )

    def retrieve_manuscript_evidence():
        return _manuscript_registry().evidence.aggregate_project_evidence(
            owner_id=owner_id,
            project_id=project["id"],
            ownership_context=ownership_context,
        )

    def generate_manuscript_outline(manuscript_id: str, include_planned_sections: bool = False):
        from research_core.services.manuscript.schemas import OutlineGenerateInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        sections = reg.generate_outline(
            owner_id,
            manuscript_id,
            OutlineGenerateInput(include_planned_sections=include_planned_sections),
        )
        return {"manuscript_id": manuscript_id, "sections": sections}

    def generate_manuscript_section(
        manuscript_id: str,
        section_id: str,
        objective: str = "",
        target_word_count: int = 400,
    ):
        from research_core.services.manuscript.schemas import SectionGenerateInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        return reg.generate_section(
            owner_id,
            manuscript_id,
            section_id,
            SectionGenerateInput(
                objective=objective,
                target_word_count=target_word_count,
                save_as_suggestion=True,
            ),
        )

    def revise_manuscript_section(
        manuscript_id: str,
        section_id: str,
        mode: str = "rewrite",
        instructions: str = "",
        citation_keys: list[str] | None = None,
    ):
        from research_core.services.manuscript.schemas import SectionRewriteInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        return reg.rewrite_section(
            owner_id,
            manuscript_id,
            section_id,
            SectionRewriteInput(
                mode=mode,
                instructions=instructions,
                citation_keys=citation_keys or [],
                save_as_suggestion=True,
            ),
        )

    def validate_manuscript_citations(manuscript_id: str, citation_style: str | None = None):
        from research_core.services.manuscript.schemas import CitationValidateInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        return reg.validate_citations(
            owner_id, manuscript_id, CitationValidateInput(citation_style=citation_style)
        )

    def validate_manuscript_claims(manuscript_id: str):
        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        return reg.validate_claims(owner_id, manuscript_id)

    def generate_manuscript_figure_or_table(
        manuscript_id: str,
        artifact_kind: str = "table",
        artifact_type: str = "main_evaluation_results",
        title: str | None = None,
    ):
        from research_core.services.manuscript.schemas import FigureGenerateInput, TableGenerateInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        if artifact_kind == "figure":
            return reg.generate_figure(
                owner_id, manuscript_id, FigureGenerateInput(figure_type=artifact_type, title=title)
            )
        return reg.generate_table(
            owner_id, manuscript_id, TableGenerateInput(table_type=artifact_type, title=title)
        )

    def compare_manuscript_versions(manuscript_id: str, base_version_id: str, target_version_id: str):
        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        return reg.versioning.compare_versions(
            owner_id=owner_id,
            manuscript_id=manuscript_id,
            base_version_id=base_version_id,
            target_version_id=target_version_id,
        )

    def prepare_manuscript_export(
        manuscript_id: str,
        export_format: str = "markdown",
        target_venue: str = "",
        version_id: str | None = None,
    ):
        from research_core.services.manuscript.schemas import ManuscriptExportInput

        reg = _manuscript_registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if not ms or ms["project_id"] != project["id"]:
            raise AnalysisNotFoundError("Manuscript is not available in this project")
        # Agents can prepare export only of a version explicitly approved by the researcher.
        return reg.export_manuscript(
            owner_id,
            manuscript_id,
            ManuscriptExportInput(
                export_format=export_format, target_venue=target_venue, version_id=version_id
            ),
        )

    _GAP_CONFIG_SCHEMA = {
        "type": "object",
        "description": "Optional gap-discovery configuration.",
        "properties": {
            "minimum_gap_target": {"type": "integer"},
            "gap_discovery": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "selection_mode": {"type": "string"},
                },
            },
        },
    }

    toolset = [
        ResearchTool(
            "get_project_context",
            "List project scope and available project papers",
            get_project_context,
            parameters={"type": "object", "properties": {}, "required": []},
        ),
        ResearchTool(
            "list_project_papers",
            "List papers in the authorized current scope",
            list_project_papers,
            parameters={"type": "object", "properties": {}, "required": []},
        ),
        ResearchTool(
            "analyze_paper",
            "Analyze a project paper by paper_id",
            analyze_paper,
            parameters={
                "type": "object",
                "properties": {"paper_id": {"type": "string", "description": "UUID of the project paper to analyze."}},
                "required": ["paper_id"],
            },
        ),
        ResearchTool(
            "analyze_and_discover_gaps",
            "Analyze a project paper and discover its gaps by paper_id",
            analyze_and_discover_gaps,
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "string", "description": "UUID of the project paper to analyze."},
                    "configuration": _GAP_CONFIG_SCHEMA,
                },
                "required": ["paper_id"],
            },
        ),
        ResearchTool(
            "discover_gaps_for_saved_paper",
            "Discover gaps from an owned analysis_id without reanalyzing the PDF",
            discover_gaps_for_saved_paper,
            parameters={
                "type": "object",
                "properties": {
                    "analysis_id": {"type": "string", "description": "UUID of the saved paper analysis report."},
                    "configuration": _GAP_CONFIG_SCHEMA,
                },
                "required": ["analysis_id"],
            },
        ),
        ResearchTool(
            "get_paper_analysis",
            "Retrieve an analysis_id belonging to this project",
            get_paper_analysis,
            parameters={
                "type": "object",
                "properties": {"analysis_id": {"type": "string", "description": "UUID of the saved paper analysis."}},
                "required": ["analysis_id"],
            },
        ),
        ResearchTool(
            "get_research_gap_report",
            "Retrieve an owned research gap report by report_id",
            get_research_gap_report,
            parameters={
                "type": "object",
                "properties": {"report_id": {"type": "string", "description": "UUID of the saved gap report."}},
                "required": ["report_id"],
            },
        ),
        ResearchTool(
            "compare_research_papers",
            "Compare two or more project paper_ids",
            compare_research_papers,
            parameters={
                "type": "object",
                "properties": {
                    "paper_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Two or more distinct project paper UUIDs to compare.",
                    },
                },
                "required": ["paper_ids"],
            },
        ),
        ResearchTool(
            "get_comparison_report",
            "Retrieve an owned comparison report by comparison_id",
            get_comparison_report,
            parameters={
                "type": "object",
                "properties": {"comparison_id": {"type": "string", "description": "UUID of the comparison report."}},
                "required": ["comparison_id"],
            },
        ),
        ResearchTool(
            "save_research_note",
            "Save a note to the current project, optionally with paper_id",
            save_research_note,
            parameters={
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Note body content to save."},
                    "title": {"type": "string", "description": "Short note title."},
                    "paper_id": {"type": "string", "description": "Optional project paper UUID."},
                },
                "required": ["content"],
            },
        ),
        ResearchTool(
            "get_research_notes",
            "List saved notes for the current project",
            get_research_notes,
            parameters={"type": "object", "properties": {}, "required": []},
        ),
        ResearchTool(
            "verify_research_gap",
            "Verify an identified research gap against academic literature and external sources with evidence provenance",
            verify_research_gap,
            parameters={
                "type": "object",
                "properties": {
                    "gap_id": {"type": "string", "description": "Identifier of the research gap."},
                    "gap_title": {"type": "string", "description": "Short title of the research gap."},
                    "gap_description": {"type": "string", "description": "Detailed description of the gap."},
                    "source_gap_report_id": {"type": "string", "description": "Optional source analysis report UUID."},
                },
                "required": ["gap_id", "gap_title", "gap_description"],
            },
        ),
        ResearchTool(
            "propose_hypotheses_for_gap",
            "Generate proposed testable hypotheses for a gap (saved as proposed for researcher review and approval)",
            propose_hypotheses_for_gap,
            parameters={
                "type": "object",
                "properties": {
                    "source_gap_id": {"type": "string", "description": "Identifier of the gap."},
                    "gap_title": {"type": "string", "description": "Title of the gap."},
                    "gap_description": {"type": "string", "description": "Description of the gap."},
                    "count": {"type": "integer", "description": "Number of candidate hypotheses to propose (1-5)."},
                },
                "required": ["source_gap_id", "gap_title", "gap_description"],
            },
        ),
        ResearchTool(
            "propose_solution_designs",
            "Propose custom, hybrid, and justified pretrained solution designs for a hypothesis (saved as proposed for review)",
            propose_solution_designs,
            parameters={
                "type": "object",
                "properties": {
                    "hypothesis_id": {"type": "string", "description": "UUID of the target hypothesis."},
                    "domain_id": {"type": "string", "description": "Optional research domain plugin ID (e.g., general, ml_research)."},
                },
                "required": ["hypothesis_id"],
            },
        ),
        ResearchTool(
            "build_methodology_for_approved_solution",
            "Generate a versioned experimental methodology for an approved solution design",
            build_methodology_for_approved_solution,
            parameters={
                "type": "object",
                "properties": {
                    "solution_design_id": {"type": "string", "description": "UUID of the approved solution design."},
                },
                "required": ["solution_design_id"],
            },
        ),
        ResearchTool(
            "list_architecture_components",
            "Inspect registered neural/algorithmic architecture component building blocks",
            list_architecture_components,
            parameters={
                "type": "object",
                "properties": {"category": {"type": "string", "description": "Optional component category filter."}},
                "required": [],
            },
        ),
        ResearchTool(
            "propose_model_architectures",
            "Propose multiple candidate model architecture specifications from an approved solution design and methodology",
            propose_model_architectures,
            parameters={
                "type": "object",
                "properties": {
                    "solution_design_id": {"type": "string", "description": "UUID of approved solution design."},
                    "methodology_id": {"type": "string", "description": "Optional methodology UUID."},
                    "dataset_version_id": {"type": "string", "description": "Optional dataset version UUID."},
                    "domain_id": {"type": "string", "description": "Domain plugin ID."},
                    "framework": {"type": "string", "description": "Target framework (pytorch, tensorflow, jax)."},
                },
                "required": ["solution_design_id"],
            },
        ),
        ResearchTool(
            "validate_model_architecture",
            "Validate a model architecture specification statically against registry, tensor shapes, dataset, and methodology",
            validate_model_architecture,
            parameters={
                "type": "object",
                "properties": {"model_design_id": {"type": "string", "description": "UUID of the model design."}},
                "required": ["model_design_id"],
            },
        ),
        ResearchTool(
            "compare_model_architectures",
            "Compare two or more model architecture candidates side-by-side",
            compare_model_architectures,
            parameters={
                "type": "object",
                "properties": {
                    "model_design_id": {"type": "string", "description": "Primary model design UUID."},
                    "other_model_design_ids": {"type": "array", "items": {"type": "string"}, "description": "Other model design UUIDs."},
                },
                "required": ["model_design_id", "other_model_design_ids"],
            },
        ),
        ResearchTool(
            "generate_research_code",
            "Generate editable, versioned source code for an approved ModelDesign (does not execute code)",
            generate_research_code,
            parameters={
                "type": "object",
                "properties": {
                    "model_design_id": {"type": "string", "description": "UUID of the approved ModelDesign."},
                    "project_name": {"type": "string", "description": "Optional code workspace project name."},
                    "dataset_split_id": {"type": "string", "description": "Optional approved dataset split UUID."},
                },
                "required": ["model_design_id"],
            },
        ),
        ResearchTool(
            "validate_research_code",
            "Run static AST syntax, import safety, and architecture-consistency checks on generated code",
            validate_research_code,
            parameters={
                "type": "object",
                "properties": {"code_project_id": {"type": "string", "description": "UUID of the generated code project."}},
                "required": ["code_project_id"],
            },
        ),
        ResearchTool(
            "propose_code_repair",
            "Propose a bounded repair revision for static validation errors without overwriting original code",
            propose_code_repair,
            parameters={
                "type": "object",
                "properties": {"code_project_id": {"type": "string", "description": "UUID of the generated code project."}},
                "required": ["code_project_id"],
            },
        ),
        ResearchTool(
            "preflight_model_execution",
            "Validate approved code, dataset split, environment, and sandbox runtime capabilities prior to queueing",
            preflight_model_execution,
            parameters={
                "type": "object",
                "properties": {
                    "code_project_id": {"type": "string", "description": "UUID of the approved code project."},
                    "environment_id": {"type": "string", "description": "UUID of the validated research environment."},
                    "dataset_split_id": {"type": "string", "description": "UUID of the approved dataset split."},
                    "entry_point": {"type": "string", "description": "Project-relative Python entrypoint."},
                    "gpu_requested": {"type": "boolean", "description": "Whether GPU container passthrough is requested."},
                    "gpu_confirmed": {"type": "boolean", "description": "Explicit researcher confirmation for GPU execution."},
                },
                "required": ["code_project_id", "environment_id", "dataset_split_id"],
            },
        ),
        ResearchTool(
            "submit_model_execution",
            "Queue an approved model execution job for isolated background container execution (never runs inline)",
            submit_model_execution,
            parameters={
                "type": "object",
                "properties": {
                    "code_project_id": {"type": "string", "description": "UUID of the approved code project."},
                    "environment_id": {"type": "string", "description": "UUID of the validated research environment."},
                    "dataset_split_id": {"type": "string", "description": "UUID of the approved dataset split."},
                    "entry_point": {"type": "string", "description": "Project-relative Python entrypoint."},
                    "batch_size": {"type": "integer", "description": "Training batch size."},
                    "epoch_limit": {"type": "integer", "description": "Maximum epoch limit."},
                    "seed": {"type": "integer", "description": "Random seed."},
                    "gpu_requested": {"type": "boolean", "description": "Whether GPU container passthrough is requested."},
                    "gpu_confirmed": {"type": "boolean", "description": "Explicit confirmation required for GPU execution."},
                },
                "required": ["code_project_id", "environment_id", "dataset_split_id"],
            },
        ),
        ResearchTool(
            "get_execution_status",
            "Inspect sandboxed execution job status, bounded logs, and registered output artifacts",
            get_execution_status,
            parameters={
                "type": "object",
                "properties": {"execution_id": {"type": "string", "description": "UUID of the execution job."}},
                "required": ["execution_id"],
            },
        ),
        ResearchTool(
            "cancel_model_execution",
            "Cancel a queued or running sandboxed execution job belonging to the current project",
            cancel_model_execution,
            parameters={
                "type": "object",
                "properties": {
                    "execution_id": {"type": "string", "description": "UUID of the execution job."},
                    "reason": {"type": "string", "description": "Optional cancellation reason."},
                },
                "required": ["execution_id"],
            },
        ),
        ResearchTool(
            "create_experiment",
            "Create a project-scoped Experiment from explicitly selected approved research inputs and configuration",
            create_experiment,
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Experiment name."},
                    "research_objective": {"type": "string", "description": "Scientific objective of the experiment."},
                    "configuration": {"type": "object", "description": "Full ExperimentConfigSnapshot object."},
                    "description": {"type": "string", "description": "Optional experiment description."},
                    "change_summary": {"type": "string", "description": "Initial configuration summary."},
                },
                "required": ["name", "research_objective", "configuration"],
            },
        ),
        ResearchTool(
            "get_experiment",
            "Retrieve an experiment with its immutable configuration versions and execution runs",
            get_experiment,
            parameters={
                "type": "object",
                "properties": {"experiment_id": {"type": "string", "description": "UUID of the experiment."}},
                "required": ["experiment_id"],
            },
        ),
        ResearchTool(
            "list_experiments",
            "List experiments created inside the current research project",
            list_experiments,
            parameters={"type": "object", "properties": {}, "required": []},
        ),
        ResearchTool(
            "create_experiment_configuration",
            "Create a new immutable configuration version for an experiment without mutating previous versions",
            create_experiment_configuration,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_id": {"type": "string", "description": "UUID of the experiment."},
                    "configuration": {"type": "object", "description": "Updated ExperimentConfigSnapshot object."},
                    "change_summary": {"type": "string", "description": "Summary of what changed in this configuration."},
                    "parent_version_id": {"type": "string", "description": "Optional parent config version UUID."},
                },
                "required": ["experiment_id", "configuration", "change_summary"],
            },
        ),
        ResearchTool(
            "submit_experiment_run",
            "Submit an approved experiment run to the sandboxed execution queue (requires approved_for_execution=true)",
            submit_experiment_run,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_id": {"type": "string", "description": "UUID of the experiment."},
                    "approved_for_execution": {"type": "boolean", "description": "Explicit researcher approval flag (must be true to queue)."},
                    "config_version_id": {"type": "string", "description": "Optional specific configuration version UUID."},
                    "gpu_confirmed": {"type": "boolean", "description": "Explicit confirmation if GPU execution is requested."},
                    "notes": {"type": "string", "description": "Optional run notes."},
                },
                "required": ["experiment_id", "approved_for_execution"],
            },
        ),
        ResearchTool(
            "get_experiment_run_status",
            "Inspect an experiment run's synchronized execution job status and provenance",
            get_experiment_run_status,
            parameters={
                "type": "object",
                "properties": {"run_id": {"type": "string", "description": "UUID of the experiment run."}},
                "required": ["run_id"],
            },
        ),
        ResearchTool(
            "get_experiment_metrics",
            "Retrieve measured and validated metrics (including time-series) for an experiment or specific run",
            get_experiment_metrics,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_id": {"type": "string", "description": "UUID of the experiment."},
                    "run_id": {"type": "string", "description": "Optional run UUID filter."},
                },
                "required": ["experiment_id"],
            },
        ),
        ResearchTool(
            "get_experiment_reproducibility",
            "Inspect the reproducibility manifest, SHA-256 fingerprint, missing fields, and explicit limitations for a run",
            get_experiment_reproducibility,
            parameters={
                "type": "object",
                "properties": {"run_id": {"type": "string", "description": "UUID of the experiment run."}},
                "required": ["run_id"],
            },
        ),
        ResearchTool(
            "compare_experiments",
            "Compare two or more experiments or runs descriptively without automated ranking or fabricated scores",
            compare_experiments,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_ids": {"type": "array", "items": {"type": "string"}, "description": "Experiment UUIDs to compare."},
                    "run_ids": {"type": "array", "items": {"type": "string"}, "description": "Specific run UUIDs to compare."},
                    "metric_names": {"type": "array", "items": {"type": "string"}, "description": "Optional metric names filter."},
                },
                "required": [],
            },
        ),
        ResearchTool(
            "evaluate_experiment_run",
            "Compute verified metrics from a completed run's prediction artifact with split and checksum validation",
            evaluate_experiment_run,
            parameters={
                "type": "object",
                "properties": {
                    "run_id": {"type": "string", "description": "Completed experiment run UUID."},
                    "task_type": {"type": "string", "description": "Task type (classification, regression, speech_recognition, nlp, vision, tabular, custom)."},
                    "domain_id": {"type": "string", "description": "Domain plugin ID."},
                    "split_name": {"type": "string", "description": "Evaluation split name (validation/test)."},
                    "selected_metrics": {"type": "array", "items": {"type": "string"}, "description": "Metrics to compute."},
                    "allow_final_test_evaluation": {"type": "boolean", "description": "Explicit final test split confirmation."},
                },
                "required": ["run_id"],
            },
        ),
        ResearchTool(
            "get_evaluation_results",
            "Retrieve verified metric results and reproducibility link for a saved evaluation",
            get_evaluation_results,
            parameters={
                "type": "object",
                "properties": {"evaluation_id": {"type": "string", "description": "Evaluation UUID."}},
                "required": ["evaluation_id"],
            },
        ),
        ResearchTool(
            "compare_model_evaluations",
            "Compare compatible model evaluations with dataset/split compatibility checks",
            compare_model_evaluations,
            parameters={
                "type": "object",
                "properties": {"evaluation_ids": {"type": "array", "items": {"type": "string"}, "description": "Evaluation UUIDs to compare."}},
                "required": ["evaluation_ids"],
            },
        ),
        ResearchTool(
            "run_statistical_analysis",
            "Run paired or independent hypothesis testing, bootstrap CIs, effect sizes, and multiple-testing corrections on sample-level scores",
            run_statistical_analysis,
            parameters={
                "type": "object",
                "properties": {
                    "candidate_evaluation_id": {"type": "string", "description": "Candidate evaluation UUID."},
                    "baseline_evaluation_id": {"type": "string", "description": "Baseline evaluation UUID."},
                    "metric_name": {"type": "string", "description": "Sample-level metric name (e.g., accuracy, wer)."},
                    "test_method": {"type": "string", "description": "Optional specific test method."},
                    "alpha": {"type": "number", "description": "Significance threshold alpha (default 0.05)."},
                    "multiple_testing_correction": {"type": "string", "description": "holm, benjamini_hochberg, or none."},
                },
                "required": ["candidate_evaluation_id", "baseline_evaluation_id", "metric_name"],
            },
        ),
        ResearchTool(
            "create_ablation_study",
            "Create a controlled component-removal ablation study with confounder checks (requires explicit researcher approval)",
            create_ablation_study,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_id": {"type": "string", "description": "Baseline experiment UUID."},
                    "name": {"type": "string", "description": "Ablation study name."},
                    "baseline_run_id": {"type": "string", "description": "Succeeded baseline run UUID."},
                    "target_metric": {"type": "string", "description": "Target metric name."},
                    "variants": {"type": "array", "items": {"type": "object"}, "description": "Ablated variant records."},
                    "approved_by_researcher": {"type": "boolean", "description": "Must be true after explicit researcher approval."},
                },
                "required": ["experiment_id", "name", "baseline_run_id", "target_metric", "variants"],
            },
        ),
        ResearchTool(
            "get_error_analysis",
            "Inspect actual misclassifications, residuals, speech edit errors, and pseudonymous group breakdowns for an evaluation",
            get_error_analysis,
            parameters={
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "Evaluation UUID."},
                    "group_by_field": {"type": "string", "description": "Optional pseudonymous metadata group field."},
                },
                "required": ["evaluation_id"],
            },
        ),
        ResearchTool(
            "create_robustness_evaluation",
            "Evaluate model degradation under domain robustness perturbations using verified sandbox prediction artifacts",
            create_robustness_evaluation,
            parameters={
                "type": "object",
                "properties": {
                    "run_id": {"type": "string", "description": "Experiment run UUID."},
                    "evaluation_id": {"type": "string", "description": "Baseline evaluation UUID."},
                    "transformation_id": {"type": "string", "description": "Registered perturbation ID."},
                    "perturbed_predictions_artifact_id": {"type": "string", "description": "Artifact UUID of perturbed predictions."},
                    "domain_id": {"type": "string", "description": "Domain plugin ID."},
                    "severity_level": {"type": "number", "description": "Perturbation severity level."},
                },
                "required": ["run_id", "evaluation_id", "transformation_id", "perturbed_predictions_artifact_id"],
            },
        ),
        ResearchTool(
            "propose_optimization",
            "Create an evidence-grounded model optimization hypothesis awaiting researcher approval",
            propose_optimization,
            parameters={
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "Source evaluation UUID."},
                    "category": {"type": "string", "description": "Proposal category."},
                    "title": {"type": "string", "description": "Concise proposal title."},
                    "proposed_change": {"type": "object", "description": "Structured parameter/architecture change."},
                    "expected_effect_hypothesis": {"type": "string", "description": "Explicitly labeled hypothesis."},
                    "reasoning": {"type": "string", "description": "Evidence-grounded reasoning."},
                    "validation_plan": {"type": "string", "description": "Controlled validation plan."},
                },
                "required": ["evaluation_id", "category", "title", "proposed_change", "expected_effect_hypothesis", "reasoning", "validation_plan"],
            },
        ),
        ResearchTool(
            "create_optimization_study",
            "Plan a bounded hyperparameter optimization study awaiting explicit researcher approval before launching runs",
            create_optimization_study,
            parameters={
                "type": "object",
                "properties": {
                    "experiment_id": {"type": "string", "description": "Experiment UUID."},
                    "name": {"type": "string", "description": "Study name."},
                    "objective_metric": {"type": "string", "description": "Non-test validation objective metric."},
                    "search_space": {"type": "array", "items": {"type": "object"}, "description": "Bounded search parameters."},
                    "strategy": {"type": "string", "description": "grid_search, random_search, bayesian_optimization, successive_halving, or hyperband."},
                    "direction": {"type": "string", "description": "maximize or minimize."},
                    "trial_budget": {"type": "integer", "description": "Maximum planned trials."},
                },
                "required": ["experiment_id", "name", "objective_metric", "search_space"],
            },
        ),
        ResearchTool(
            "get_optimization_status",
            "Inspect hyperparameter optimization study trials, budgets, and objective metrics",
            get_optimization_status,
            parameters={
                "type": "object",
                "properties": {"study_id": {"type": "string", "description": "Optimization study UUID."}},
                "required": ["study_id"],
            },
        ),
        ResearchTool(
            "generate_evaluation_report",
            "Assemble a structured evidence-traceable evaluation report for an evaluation",
            generate_evaluation_report,
            parameters={
                "type": "object",
                "properties": {"evaluation_id": {"type": "string", "description": "Evaluation UUID."}},
                "required": ["evaluation_id"],
            },
        ),
        ResearchTool(
            "create_manuscript",
            "Create a project-scoped ResearchManuscript workspace record initialized from verified project evidence",
            create_manuscript,
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Manuscript title."},
                    "research_area": {"type": "string", "description": "Research domain or area."},
                    "manuscript_type": {"type": "string", "description": "research_article, conference_paper, review_article, short_paper, technical_report, or thesis_chapter."},
                    "target_venue": {"type": "string", "description": "Optional target conference or journal."},
                    "citation_style": {"type": "string", "description": "IEEE, APA 7, ACM, Chicago, or Vancouver."},
                },
                "required": ["title"],
            },
        ),
        ResearchTool(
            "retrieve_manuscript_evidence",
            "Aggregate all project literature, gap, methodology, dataset, architecture, experiment, evaluation, statistical, and reproducibility evidence",
            retrieve_manuscript_evidence,
            parameters={"type": "object", "properties": {}, "required": []},
        ),
        ResearchTool(
            "generate_manuscript_outline",
            "Generate an adaptive manuscript section outline based on actual evidence coverage",
            generate_manuscript_outline,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "include_planned_sections": {"type": "boolean", "description": "Whether to include sections lacking evidence yet."},
                },
                "required": ["manuscript_id"],
            },
        ),
        ResearchTool(
            "generate_manuscript_section",
            "Draft one manuscript section proposal strictly grounded in verified project evidence (awaits researcher review)",
            generate_manuscript_section,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "section_id": {"type": "string", "description": "Section UUID."},
                    "objective": {"type": "string", "description": "Optional section objective."},
                    "target_word_count": {"type": "integer", "description": "Target length in words."},
                },
                "required": ["manuscript_id", "section_id"],
            },
        ),
        ResearchTool(
            "revise_manuscript_section",
            "Propose a section rewrite or refinement without overwriting researcher-written text",
            revise_manuscript_section,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "section_id": {"type": "string", "description": "Section UUID."},
                    "mode": {"type": "string", "description": "rewrite, grammar, tone, concise, explain, expand, summarize, or cite."},
                    "instructions": {"type": "string", "description": "Revision instructions."},
                    "citation_keys": {"type": "array", "items": {"type": "string"}, "description": "Optional citation keys to insert."},
                },
                "required": ["manuscript_id", "section_id"],
            },
        ),
        ResearchTool(
            "validate_manuscript_citations",
            "Validate citation keys, detect missing bibliographic fields or duplicates, and renumber IEEE references",
            validate_manuscript_citations,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "citation_style": {"type": "string", "description": "Optional citation style override."},
                },
                "required": ["manuscript_id"],
            },
        ),
        ResearchTool(
            "validate_manuscript_claims",
            "Validate scientific claims against evidence, evaluation numbers, statistical provenance, and test-split guards",
            validate_manuscript_claims,
            parameters={
                "type": "object",
                "properties": {"manuscript_id": {"type": "string", "description": "Manuscript UUID."}},
                "required": ["manuscript_id"],
            },
        ),
        ResearchTool(
            "generate_manuscript_figure_or_table",
            "Generate a publication-ready SVG figure or Markdown/LaTeX table grounded strictly in recorded project artifacts",
            generate_manuscript_figure_or_table,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "artifact_kind": {"type": "string", "description": "figure or table."},
                    "artifact_type": {"type": "string", "description": "Specific figure_type or table_type."},
                    "title": {"type": "string", "description": "Optional title."},
                },
                "required": ["manuscript_id"],
            },
        ),
        ResearchTool(
            "compare_manuscript_versions",
            "Compare two immutable manuscript versions showing section-level diffs and evidence changes",
            compare_manuscript_versions,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "base_version_id": {"type": "string", "description": "Base version UUID."},
                    "target_version_id": {"type": "string", "description": "Target version UUID."},
                },
                "required": ["manuscript_id", "base_version_id", "target_version_id"],
            },
        ),
        ResearchTool(
            "prepare_manuscript_export",
            "Export an immutable researcher-approved manuscript version to markdown, latex, or pdf (never self-approves or publishes)",
            prepare_manuscript_export,
            parameters={
                "type": "object",
                "properties": {
                    "manuscript_id": {"type": "string", "description": "Manuscript UUID."},
                    "export_format": {"type": "string", "description": "markdown, latex, pdf, or docx."},
                    "target_venue": {"type": "string", "description": "Optional target venue formatting."},
                    "version_id": {"type": "string", "description": "Optional approved version UUID."},
                },
                "required": ["manuscript_id"],
            },
        ),
        ResearchTool(
            "list_project_research_gaps",
            "List persistent research gaps in this project using the four canonical lifecycle statuses (active, investigating, verified, discarded) and verification counts",
            list_project_research_gaps,
            parameters={
                "type": "object",
                "properties": {
                    "status_filter": {
                        "type": "string",
                        "description": "Optional canonical lifecycle status filter: active, investigating, verified, or discarded.",
                    }
                },
                "required": [],
            },
        ),
        ResearchTool(
            "get_research_gap_details",
            "Fetch full research gap details, version history, verification reports, and evidence",
            get_research_gap_details,
            parameters={
                "type": "object",
                "properties": {"gap_id": {"type": "string", "description": "ResearchGap UUID."}},
                "required": ["gap_id"],
            },
        ),
        ResearchTool(
            "verify_gap_with_mode",
            "Run gap verification in mode 'llm' (internal critique), 'web' (external search), or 'combined'",
            verify_gap_with_mode,
            parameters={
                "type": "object",
                "properties": {
                    "gap_id": {"type": "string", "description": "ResearchGap UUID."},
                    "mode": {"type": "string", "description": "llm, web, or combined."},
                    "search_queries": {"type": "array", "items": {"type": "string"}, "description": "Optional verification queries."},
                },
                "required": ["gap_id"],
            },
        ),
        ResearchTool(
            "propose_gap_revision",
            "Propose an edit to refine the gap scope or description (creates pending proposal requiring researcher approval)",
            propose_gap_revision,
            parameters={
                "type": "object",
                "properties": {
                    "gap_id": {"type": "string", "description": "ResearchGap UUID."},
                    "instruction": {"type": "string", "description": "What refinement to propose."},
                    "rationale": {"type": "string", "description": "Justification for the proposed edit."},
                },
                "required": ["gap_id"],
            },
        ),
        ResearchTool(
            "propose_gap_split_plan",
            "Propose splitting a broad gap into focused child gaps (creates pending proposal requiring researcher approval)",
            propose_gap_split_plan,
            parameters={
                "type": "object",
                "properties": {
                    "gap_id": {"type": "string", "description": "ResearchGap UUID."},
                    "rationale": {"type": "string", "description": "Why the gap should be split."},
                },
                "required": ["gap_id"],
            },
        ),
    ]
    if web_search_enabled and web_search_is_configured():
        toolset.append(_build_web_search_tool(cancel_event=cancel_event))
    filtered_toolset = _select_tools_for_intent(toolset, intent_message)
    from research_core.agents.graph import create_research_agent
    from research_core.agents.runtime import ResearchAgentRuntime
    from research_core.providers.llm.model_router import RoleBasedModelRouter
    from research_core.providers.llm.registry import get_provider_registry

    selected_provider = provider
    if selected_provider is None:
        selected_provider = RoleBasedModelRouter(get_provider_registry()).select(
            role=role,
            requires_structured_output=True,
            requires_tool_calling=True,
            requires_streaming=True,
        ).provider
    graph = create_research_agent(selected_provider, ResearchToolRegistry(filtered_toolset), max_iterations=5, checkpointer=checkpointer)
    return ResearchAgentRuntime(graph), chat_repository, get_project_context()
