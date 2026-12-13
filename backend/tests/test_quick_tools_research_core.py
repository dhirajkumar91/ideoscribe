from types import SimpleNamespace

import pytest

import api.services.quick_tools as quick_tools
from fastapi import HTTPException


PDF = b"%PDF-1.7\nvalid test bytes"


class FakeRepository:
    def find_paper_analysis(self, *args, **kwargs):
        return None


class FakePaperService:
    provider = SimpleNamespace(model="test-model")
    repository = FakeRepository()

    def __init__(self):
        self.calls = []

    def analyze(self, path):
        self.calls.append(path)
        return SimpleNamespace(
            metadata=SimpleNamespace(analysis_id="paper-id"),
            analysis=SimpleNamespace(model_dump=lambda **kwargs: {"paper_title": "Test paper"}),
            model_dump=lambda **kwargs: {"metadata": {"analysis_id": "paper-id"}, "analysis": {"paper_title": "Test paper"}},
        )


def test_quick_tools_uses_research_core_and_preserves_paper_response(monkeypatch):
    paper_service = FakePaperService()
    monkeypatch.setattr(quick_tools, "_services", lambda: (paper_service.repository, paper_service, None, None, None))
    result = quick_tools.analyze_paper("paper.pdf", PDF)
    assert result == {"status": "completed", "cached": False, "report_id": "paper-id", "report": {"paper_title": "Test paper"}}
    assert len(paper_service.calls) == 1


@pytest.mark.parametrize("workflow_status", ["success", "partial_success"])
def test_pdf_gap_route_uses_shared_workflow_and_returns_recovery_ids(monkeypatch, workflow_status):
    paper_service = FakePaperService()
    result = SimpleNamespace(
        status=workflow_status,
        paper_analysis_id="paper-id",
        gap_report_id="gap-id" if workflow_status == "success" else None,
        paper_analysis={"metadata": {"analysis_id": "paper-id"}},
        gap_analysis={"report": {"potential_research_gaps": []}} if workflow_status == "success" else None,
        error={"code": "GAP_ANALYSIS_FAILED", "message": "retry from saved analysis"} if workflow_status == "partial_success" else None,
    )

    class Workflow:
        calls = []
        def analyze_and_discover_gaps(self, document, config):
            self.calls.append((document, config))
            return result

    workflow = Workflow()
    monkeypatch.setattr(quick_tools, "_services", lambda: (paper_service.repository, paper_service, object(), None, workflow))
    response = quick_tools.run_research_gap([("paper.pdf", PDF)], None)
    assert response["status"] == ("partial_success" if workflow_status == "partial_success" else "completed")
    assert response["paper_analysis_ids"] == ["paper-id"]
    assert response["report_id"] == ("gap-id" if workflow_status == "success" else None)
    assert len(workflow.calls) == 1


def test_invalid_upload_rejected_before_creating_services(monkeypatch):
    monkeypatch.setattr(quick_tools, "_services", lambda: pytest.fail("provider setup must not occur"))
    with pytest.raises(HTTPException) as caught:
        quick_tools.analyze_paper("bad.txt", b"not a PDF")
    assert caught.value.status_code == 415


def test_active_quick_tools_no_longer_imports_legacy_analyzer():
    import inspect
    source = inspect.getsource(quick_tools)
    assert "research_gap_analyzer" not in source
