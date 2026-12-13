import sys
import types
import builtins

import pytest


class FakeFastMCP:
    def __init__(self, name):
        self.name, self.tools, self.resources, self.prompts = name, {}, {}, {}
    def _register(self, collection):
        def decorator(function):
            collection[function.__name__] = function
            return function
        return decorator
    def tool(self): return self._register(self.tools)
    def resource(self, uri):
        def decorator(function):
            self.resources[uri] = function
            return function
        return decorator
    def prompt(self): return self._register(self.prompts)
    def run(self, transport): self.transport = transport


def install_fake_sdk(monkeypatch):
    mcp = types.ModuleType("mcp")
    server = types.ModuleType("mcp.server")
    fastmcp = types.ModuleType("mcp.server.fastmcp")
    fastmcp.FastMCP = FakeFastMCP
    monkeypatch.setitem(sys.modules, "mcp", mcp)
    monkeypatch.setitem(sys.modules, "mcp.server", server)
    monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", fastmcp)


def test_server_registers_tools_resources_prompts_and_runs(monkeypatch):
    install_fake_sdk(monkeypatch)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig
    app = create_server(MCPConfig(repository_backend="none"), provider=object())
    assert set(app.tools) == {
        "analyze_paper", "get_paper_analysis", "discover_research_gaps",
        "compare_research_papers", "get_research_gap_report",
        "get_comparison_report", "list_paper_analyses",
        "discover_gaps_for_saved_paper", "analyze_and_discover_gaps",
    }
    assert len(app.resources) == 5 and len(app.prompts) == 3
    assert "repository" in app.tools["get_paper_analysis"]("x")["error"]["message"]
    app.run(transport="stdio")
    assert app.transport == "stdio"


def test_missing_official_sdk_has_install_instruction(monkeypatch):
    real_import = builtins.__import__
    def without_fastmcp(name, *args, **kwargs):
        if name == "mcp.server.fastmcp":
            raise ImportError("simulated missing SDK")
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", without_fastmcp)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig
    with pytest.raises(RuntimeError, match="pip install mcp"):
        create_server(MCPConfig(repository_backend="none"), provider=object())


def test_combined_and_saved_gap_tools_delegate_to_shared_workflow(monkeypatch, tmp_path):
    install_fake_sdk(monkeypatch)
    import mcp_server.server as server
    from mcp_server.config import MCPConfig

    calls = []

    class Workflow:
        def __init__(self, paper_service, gap_service):
            pass
        def analyze_and_discover_gaps(self, path, config, *, model, temperature):
            calls.append(("combined", path, config, model, temperature))
            return type("Result", (), {"model_dump": lambda self, **kwargs: {"status": "success", "paper_analysis_id": "p1", "gap_report_id": "g1"}})()
        def discover_gaps_for_saved_paper(self, analysis_id, repository, config, *, model):
            calls.append(("saved", analysis_id, config, model))
            return {"paper_analysis_id": analysis_id, "gap_report_id": "g2"}

    monkeypatch.setattr(server, "ResearchWorkflowService", Workflow)
    app = server.create_server(MCPConfig(repository_backend="none", upload_directory=tmp_path), provider=object())
    pdf_path = str(tmp_path / "doc.pdf")
    assert app.tools["analyze_and_discover_gaps"](pdf_path, {"minimum_gap_target": 2}, "model", 0.3)["gap_report_id"] == "g1"
    assert app.tools["discover_gaps_for_saved_paper"]("p1", {"minimum_gap_target": 3}, "model")["gap_report_id"] == "g2"
    assert calls == [
        ("combined", pdf_path, {"minimum_gap_target": 2}, "model", 0.3),
        ("saved", "p1", {"minimum_gap_target": 3}, "model"),
    ]


def test_repository_identifier_is_used_for_retrieval(monkeypatch):
    install_fake_sdk(monkeypatch)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig

    class Repository:
        requested_id = None
        def get_paper_analysis(self, analysis_id):
            self.requested_id = analysis_id
            return {"metadata": {"analysis_id": None}, "analysis": {"paper_title": "stored"}}

    repository = Repository()
    app = create_server(MCPConfig(repository_backend="none"), provider=object(), repository=repository)
    result = app.tools["get_paper_analysis"]("canonical-db-id")
    assert repository.requested_id == "canonical-db-id"
    assert result["metadata"]["analysis_id"] == "canonical-db-id"


def test_json_repository_retrieval_and_listing_tools(monkeypatch, tmp_path):
    install_fake_sdk(monkeypatch)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig
    from adapters.persistence.json_file import JSONFileRepository

    repo = JSONFileRepository(tmp_path)
    paper = {
        "metadata": {"analysis_id": None, "created_at": "2026-12-12T00:00:00Z", "status": "success", "provider": {"provider": "mock", "model": "mock", "usage": None}},
        "document_name": "sample.pdf", "source_metadata": {"source_sha256": "sha"},
        "analysis": {"paper_title": "Stored", "research_objectives": [], "problem_statement": "", "methodology": [], "algorithms": [], "datasets": [], "evaluation_metrics": [], "major_findings": [], "limitations": [], "unanswered_questions": [], "future_research_directions": [], "supporting_evidence": []},
    }
    paper_id = repo.save_paper_analysis(paper)
    gap = {"metadata": {"analysis_id": None, "created_at": "2026-12-12T00:00:00Z", "status": "success", "provider": {"provider": "mock", "model": "mock", "usage": None}}, "configuration_applied": {}, "source_analysis_ids": [paper_id], "report": {"potential_research_gaps": []}}
    gap_id = repo.save_gap_analysis(gap)
    comparison = {"metadata": {"analysis_id": None, "created_at": "2026-12-12T00:00:00Z", "status": "success", "provider": {"provider": "mock", "model": "mock", "usage": None}}, "source_analysis_ids": [paper_id], "report": {"cross_paper_comparison": {}}}
    comparison_id = repo.save_comparison(comparison)

    app = create_server(MCPConfig(repository_backend="json", json_storage_directory=tmp_path), provider=object())
    assert app.tools["get_paper_analysis"](paper_id)["metadata"]["analysis_id"] == paper_id
    assert app.tools["get_research_gap_report"](gap_id)["metadata"]["analysis_id"] == gap_id
    assert app.tools["get_comparison_report"](comparison_id)["metadata"]["analysis_id"] == comparison_id
    page = app.tools["list_paper_analyses"](0, 10)
    assert page["total"] == 1 and page["items"][0]["analysis_id"] == paper_id


def test_no_repository_behavior_is_explicit(monkeypatch):
    install_fake_sdk(monkeypatch)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig
    app = create_server(MCPConfig(repository_backend="none"), provider=object())
    assert "No repository is configured" in app.tools["get_paper_analysis"]("id")["error"]["message"]
    assert "No repository is configured" in app.tools["get_research_gap_report"]("id")["error"]["message"]


def test_mcp_pdf_tools_reject_paths_outside_allowed_directories(monkeypatch, tmp_path):
    install_fake_sdk(monkeypatch)
    from mcp_server.server import create_server
    from mcp_server.config import MCPConfig

    app = create_server(MCPConfig(repository_backend="none", upload_directory=tmp_path), provider=object())
    result = app.tools["analyze_paper"](str(tmp_path.parent / "private.pdf"))
    assert result["error"]["code"] == "ResearchInputValidationError"


def test_repository_configuration_defaults_and_environment_precedence(monkeypatch, tmp_path):
    from mcp_server.config import MCPConfig
    from adapters.persistence.json_file import default_storage_directory
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "none")
    monkeypatch.setenv("RESEARCH_JSON_STORAGE_DIR", str(tmp_path))
    config = MCPConfig.from_env()
    assert config.repository_backend == "none"
    assert config.json_storage_directory == tmp_path
    assert "research_core" not in str(default_storage_directory()).lower()


def test_invalid_repository_backend_is_rejected(monkeypatch):
    from mcp_server.config import MCPConfig
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "sqlite")
    with pytest.raises(ValueError, match="json.*none"):
        MCPConfig.from_env()


def test_analysis_validation_error_keeps_safe_field_details():
    from mcp_server.server import _public_error
    from research_core.exceptions import AnalysisParsingError
    result = _public_error(AnalysisParsingError(
        "schema mismatch",
        validation_errors=[{"field_path": "research_domain", "error_type": "string_type", "expected": "Input should be a valid string"}],
        retry_attempted=True,
    ))
    assert result["error"]["validation_errors"][0]["field_path"] == "research_domain"
    assert result["error"]["retry_attempted"] is True
