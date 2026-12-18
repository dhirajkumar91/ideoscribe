from types import SimpleNamespace

from research_core.exceptions import AnalysisParsingError, ProviderGenerationError
from research_core.services.research_workflow import ResearchWorkflowService


class PaperService:
    def __init__(self, result=None):
        self.calls = 0
        self.result = result or SimpleNamespace(
            metadata=SimpleNamespace(analysis_id="paper-id"),
            model_dump=lambda **kwargs: {"metadata": {"analysis_id": "paper-id"}, "analysis": {"paper_title": "A"}},
        )

    def analyze(self, *args, **kwargs):
        self.calls += 1
        return self.result


class GapService:
    def __init__(self, should_fail=False):
        self.calls = 0
        self.should_fail = should_fail

    def analyze(self, *args, **kwargs):
        self.calls += 1
        if self.should_fail:
            raise ProviderGenerationError("gap provider unavailable")
        return SimpleNamespace(
            metadata=SimpleNamespace(analysis_id="gap-id"),
            model_dump=lambda **kwargs: {"metadata": {"analysis_id": "gap-id"}},
        )


def test_combined_workflow_returns_both_canonical_ids():
    paper, gap = PaperService(), GapService()
    result = ResearchWorkflowService(paper, gap).analyze_and_discover_gaps("paper.pdf")
    assert result.status == "success"
    assert result.paper_analysis_id == "paper-id"
    assert result.gap_report_id == "gap-id"
    assert (paper.calls, gap.calls) == (1, 1)


def test_combined_workflow_keeps_paper_analysis_on_gap_failure():
    paper, gap = PaperService(), GapService(should_fail=True)
    result = ResearchWorkflowService(paper, gap).analyze_and_discover_gaps("paper.pdf")
    assert result.status == "partial_success"
    assert result.paper_analysis_id == "paper-id"
    assert result.gap_report_id is None
    assert result.error["code"] == "GAP_ANALYSIS_FAILED"
    assert result.error["failure_stage"] == "provider_generation"
    assert result.error["exception_category"] == "ProviderGenerationError"
    assert result.error["correlation_id"]
    assert result.error["corrective_retry_attempted"] is False
    assert result.error["diagnostic_message"]


def test_gap_schema_failure_reports_stage_and_corrective_retry():
    class InvalidGap(GapService):
        def analyze(self, *args, **kwargs):
            raise AnalysisParsingError(
                "invalid schema response", validation_errors=[{"field_path": "overall_conclusion"}], retry_attempted=True
            )

    result = ResearchWorkflowService(PaperService(), InvalidGap()).analyze_and_discover_gaps("paper.pdf")
    assert result.status == "partial_success"
    assert result.paper_analysis_id == "paper-id"
    assert result.error["failure_stage"] == "schema_validation"
    assert result.error["corrective_retry_attempted"] is True


def test_saved_paper_gap_flow_does_not_reanalyze_document():
    paper, gap = PaperService(), GapService()
    saved = {"metadata": {"analysis_id": "paper-id"}, "analysis": {"paper_title": "A"}}

    class Repository:
        def get_paper_analysis(self, record_id):
            assert record_id == "paper-id"
            return saved

    result = ResearchWorkflowService(paper, gap).discover_gaps_for_saved_paper("paper-id", Repository())
    assert result["paper_analysis_id"] == "paper-id"
    assert result["gap_report_id"] == "gap-id"
    assert paper.calls == 0
    assert gap.calls == 1
