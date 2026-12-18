import json

import pytest
from uuid import UUID, uuid4

from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.exceptions import AnalysisParsingError, DocumentValidationError, InsufficientAnalysisInputError, ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.schemas.comparison import SinglePaperGapReport
from research_core.schemas.research_gap import ResearchGapConfig
from research_core.services.comparison import ComparisonService
from research_core.services.gap_analysis import GapAnalysisService
from research_core.services.paper_analysis import PaperAnalysisService
from adapters.persistence.json_file import JSONFileRepository
from research_core.utils.json_parser import parse_json_response


PAPER = {
    "paper_title": "A study",
    "research_objectives": [], "problem_statement": "problem", "methodology": [],
    "algorithms": [], "datasets": [], "evaluation_metrics": [], "major_findings": [],
    "limitations": [], "unanswered_questions": [], "future_research_directions": [],
    "supporting_evidence": [],
}


class FakeProvider(LLMProvider):
    def __init__(self, text, fail=False):
        self.responses = list(text) if isinstance(text, list) else [text]
        self.fail = fail
        self.calls, self.deleted = [], []

    def upload_document(self, path):
        self.calls.append(("upload", path))
        return {"name": "remote-file"}

    def delete_document(self, document):
        self.deleted.append(document)

    def generate(self, prompt, **kwargs):
        self.calls.append(("generate", prompt, kwargs))
        if self.fail:
            raise RuntimeError("generation failed")
        return LLMResponse(self.responses.pop(0), "mock-model", "mock", {"total_tokens": 10})


class Repository:
    def __init__(self): self.saved = []; self.paper_id = "paper-id"
    def save_paper_analysis(self, value): self.saved.append(value); return self.paper_id
    def get_paper_analysis(self, analysis_id): return self.saved[0] if analysis_id == self.paper_id and self.saved else None
    def save_gap_analysis(self, value): self.saved.append(value); return "gap-id"
    def get_gap_analysis(self, _): return None
    def save_comparison(self, value): self.saved.append(value); return "comparison-id"
    def get_comparison(self, _): return None


def test_json_parser_fences_text_and_latex_escape():
    assert parse_json_response('Result:\n```json\n{"formula":"\\alpha"}\n```') == {"formula": "\\alpha"}


def test_json_parser_rejects_invalid_or_empty():
    for value in ("", "not json", '{"x":'):
        with pytest.raises(AnalysisParsingError):
            parse_json_response(value)


def test_pdf_validation_missing_empty_bad_and_size(tmp_path):
    adapter = PDFAdapter(max_bytes=8)
    with pytest.raises(DocumentValidationError): adapter.validate(tmp_path / "missing.pdf")
    empty = tmp_path / "empty.pdf"; empty.write_bytes(b"")
    with pytest.raises(DocumentValidationError): adapter.validate(empty)
    bad = tmp_path / "bad.pdf"; bad.write_bytes(b"nope")
    with pytest.raises(DocumentValidationError): adapter.validate(bad)
    big = tmp_path / "big.pdf"; big.write_bytes(b"%PDF-123456")
    with pytest.raises(DocumentValidationError): adapter.validate(big)


def test_paper_analysis_success_cleanup_and_repository(tmp_path):
    pdf = tmp_path / "My paper.pdf"; pdf.write_bytes(b"%PDF-1.7 data")
    provider = FakeProvider(json.dumps(PAPER)); repository = Repository()
    result = PaperAnalysisService(provider, PDFAdapter(tmp_path / "uploads"), repository).analyze(str(pdf))
    assert result.analysis.paper_title == "A study"
    assert provider.deleted == [{"name": "remote-file"}]
    assert repository.saved and pdf.exists()
    assert repository.saved[0]["metadata"]["analysis_id"] is None
    assert result.metadata.analysis_id == "paper-id"
    assert list((tmp_path / "uploads").iterdir()) == []


def test_invalid_temperature_and_pdf_are_rejected_before_provider_calls(tmp_path):
    provider = FakeProvider(json.dumps(PAPER))
    pdf = tmp_path / "p.pdf"; pdf.write_bytes(b"%PDF-1.7 data")
    service = PaperAnalysisService(provider, PDFAdapter(tmp_path / "uploads"))
    with pytest.raises(ResearchInputValidationError) as invalid_temperature:
        service.analyze(str(pdf), temperature=2.1)
    assert invalid_temperature.value.validation_errors[0]["field_path"] == "temperature"
    with pytest.raises(DocumentValidationError):
        service.analyze(str(tmp_path / "missing.pdf"))
    assert provider.calls == []


def test_paper_analysis_cleanup_on_generation_failure(tmp_path):
    pdf = tmp_path / "p.pdf"; pdf.write_bytes(b"%PDF-1.7 data")
    provider = FakeProvider("{}", fail=True)
    with pytest.raises(RuntimeError):
        PaperAnalysisService(provider, PDFAdapter(tmp_path / "uploads")).analyze(str(pdf))
    assert provider.deleted == [{"name": "remote-file"}]
    assert list((tmp_path / "uploads").iterdir()) == []


def test_paper_analysis_rejects_incomplete_provider_json(tmp_path):
    pdf = tmp_path / "p.pdf"; pdf.write_bytes(b"%PDF-1.7 data")
    with pytest.raises(AnalysisParsingError):
        PaperAnalysisService(FakeProvider('{"paper_title":"incomplete"}'), PDFAdapter(tmp_path / "uploads")).analyze(str(pdf))


def test_paper_analysis_persistence_reuses_existing_source_record(tmp_path):
    pdf = tmp_path / "p.pdf"; pdf.write_bytes(b"%PDF-1.7 data")
    provider = FakeProvider(json.dumps(PAPER))
    repository = JSONFileRepository(tmp_path / "records")
    service = PaperAnalysisService(provider, PDFAdapter(tmp_path / "uploads"), repository)
    first = service.analyze(str(pdf))
    second = service.analyze(str(pdf))
    assert first.metadata.analysis_id == second.metadata.analysis_id
    assert UUID(first.metadata.analysis_id)
    assert len([call for call in provider.calls if call[0] == "generate"]) == 1
    assert repository.list_paper_analyses()["total"] == 1


def test_gap_analysis_uses_existing_analysis_and_config():
    output = {
        "research_domain": "field", "analysis_scope": "single_paper",
        "configuration_applied": ResearchGapConfig().model_dump(), "dimension_wise_analysis": [],
        "potential_research_gaps": [{
            "gap_title": "gap", "primary_dimension": "dataset", "related_dimensions": [],
            "gap_description": "The dataset coverage is limited.", "why_it_matters": "It limits generalization.",
            "gap_origin": "author_stated_limitation", "supporting_papers": ["A study"],
            "evidence": [{"paper": "A study", "observation": "The paper reports one dataset.", "page_or_section": "Methods"}],
            "confidence": "medium", "confidence_reason": "The limitation is stated but its impact is not directly tested.",
        }],
        "proposed_research_opportunities": [], "overall_conclusion": "limited evidence",
    }
    provider = FakeProvider(json.dumps(output)); repo = Repository()
    result = GapAnalysisService(provider, repo).analyze(PAPER, ResearchGapConfig())
    assert result.report.potential_research_gaps[0]["gap_title"] == "gap"
    assert "single" in provider.calls[0][1].lower()
    assert result.report.analysis_scope == "single_paper"
    assert len(repo.saved) == 1
    assert provider.calls[0][2]["response_schema"] is SinglePaperGapReport
    assert "OUTPUT CONTRACT" in provider.calls[0][1]


def test_gap_analysis_reuses_persisted_result_for_same_source_config_and_model(tmp_path):
    repository = JSONFileRepository(tmp_path / "records")
    analysis_id = str(uuid4())
    source = {"metadata": {"analysis_id": analysis_id}, "document_name": "A.pdf", "analysis": PAPER}
    provider = FakeProvider(json.dumps(valid_single_gap_report()))
    service = GapAnalysisService(provider, repository)
    first = service.analyze(source)
    second = service.analyze(source)
    assert first.metadata.analysis_id == second.metadata.analysis_id
    assert len([call for call in provider.calls if call[0] == "generate"]) == 1


def valid_single_gap_report():
    return {
        "research_domain": "field", "analysis_scope": "single_paper",
        "configuration_applied": ResearchGapConfig().model_dump(), "dimension_wise_analysis": [],
        "potential_research_gaps": [], "proposed_research_opportunities": [],
        "overall_conclusion": "The analysis provides insufficient evidence for a defensible gap.",
    }


def valid_cross_gap_report():
    return {
        "research_domain": "field", "configuration_applied": ResearchGapConfig().model_dump(),
        "cross_paper_comparison": {"common_research_areas": [], "methodological_comparison": [], "contradictory_findings": []},
        "dimension_wise_analysis": [], "potential_research_gaps": [], "multi_dimensional_gaps": [],
        "proposed_research_opportunities": [], "gap_count_summary": {},
        "novelty_verification_needed": [], "overall_conclusion": "limited evidence",
    }


def test_gap_and_comparison_reports_persist_source_relationships(tmp_path):
    repository = JSONFileRepository(tmp_path / "records")
    source_ids = [str(uuid4()), str(uuid4())]
    papers = [
        {"metadata": {"analysis_id": source_ids[0]}, "document_name": "A.pdf", "analysis": PAPER},
        {"metadata": {"analysis_id": source_ids[1]}, "document_name": "B.pdf", "analysis": {**PAPER, "paper_title": "B study"}},
    ]

    gap_provider = FakeProvider(json.dumps(valid_single_gap_report()))
    gap = GapAnalysisService(gap_provider, repository).analyze(papers[0])
    assert UUID(gap.metadata.analysis_id)
    assert gap.source_analysis_ids == [source_ids[0]]
    assert repository.get_gap_analysis(gap.metadata.analysis_id)["source_analysis_ids"] == [source_ids[0]]

    comparison_provider = FakeProvider(json.dumps(valid_cross_gap_report()))
    comparison = ComparisonService(comparison_provider, repository).compare(papers)
    assert UUID(comparison.metadata.analysis_id)
    assert comparison.source_analysis_ids == source_ids
    stored = repository.get_comparison(comparison.metadata.analysis_id)
    assert stored["source_analysis_ids"] == source_ids


def test_missing_gap_field_gets_targeted_retry_and_succeeds():
    invalid = valid_single_gap_report(); invalid.pop("overall_conclusion")
    provider = FakeProvider([json.dumps(invalid), json.dumps(valid_single_gap_report())])
    result = GapAnalysisService(provider).analyze(PAPER)
    assert result.report.analysis_scope == "single_paper"
    assert len(provider.calls) == 2
    assert '"field_path": "overall_conclusion"' in provider.calls[1][1]


def test_two_pdfs_create_two_saved_analyses_and_one_persisted_comparison(tmp_path):
    repository = JSONFileRepository(tmp_path / "pipeline")
    first = tmp_path / "first.pdf"
    second = tmp_path / "second.pdf"
    first.write_bytes(b"%PDF-1.7 first paper")
    second.write_bytes(b"%PDF-1.7 second paper")
    second_paper = {**PAPER, "paper_title": "Second study"}
    provider = FakeProvider([
        json.dumps(PAPER),
        json.dumps(second_paper),
        json.dumps(valid_cross_gap_report()),
    ])
    paper_service = PaperAnalysisService(provider, PDFAdapter(tmp_path / "uploads"), repository)
    analyses = [paper_service.analyze(str(first)), paper_service.analyze(str(second))]
    assert analyses[0].metadata.analysis_id != analyses[1].metadata.analysis_id
    comparison = ComparisonService(provider, repository).compare([
        analysis.model_dump(mode="json") for analysis in analyses
    ])
    assert comparison.source_analysis_ids == [item.metadata.analysis_id for item in analyses]
    assert comparison.metadata.analysis_id
    assert repository.get_comparison(comparison.metadata.analysis_id)["source_analysis_ids"] == comparison.source_analysis_ids
    assert [call[2]["response_schema"].__name__ for call in provider.calls if call[0] == "generate" and "response_schema" in call[2]] == [
        "CrossPaperGapReport"
    ]


def test_cross_paper_schema_failure_gets_one_corrective_retry():
    invalid = valid_cross_gap_report()
    invalid.pop("overall_conclusion")
    provider = FakeProvider([json.dumps(invalid), json.dumps(valid_cross_gap_report())])
    result = ComparisonService(provider).compare([
        PAPER,
        {**PAPER, "paper_title": "Second study"},
    ])
    assert result.report.overall_conclusion == "limited evidence"
    calls = [call for call in provider.calls if call[0] == "generate"]
    assert len(calls) == 2
    assert all(call[2]["response_schema"].__name__ == "CrossPaperGapReport" for call in calls)
    assert "CORRECTION REQUIRED" in calls[1][1]


def test_incorrect_gap_field_type_returns_structured_error_after_retry():
    invalid = valid_single_gap_report(); invalid["research_domain"] = 42
    provider = FakeProvider([json.dumps(invalid), json.dumps(invalid)])
    with pytest.raises(AnalysisParsingError) as caught:
        GapAnalysisService(provider).analyze(PAPER)
    error = caught.value
    assert error.retry_attempted is True
    assert error.validation_errors[0]["field_path"] == "research_domain"
    assert error.validation_errors[0]["error_type"] == "string_type"
    assert "string" in error.validation_errors[0]["expected"].lower()
    assert len(provider.calls) == 2


def test_markdown_fenced_gap_response_is_valid():
    provider = FakeProvider("```json\n" + json.dumps(valid_single_gap_report()) + "\n```")
    assert GapAnalysisService(provider).analyze(PAPER).report.analysis_scope == "single_paper"


def test_empty_analysis_and_invalid_configuration_are_rejected_before_generation():
    provider = FakeProvider(json.dumps(valid_single_gap_report()))
    service = GapAnalysisService(provider)
    with pytest.raises(InsufficientAnalysisInputError): service.analyze({})
    with pytest.raises(ResearchInputValidationError) as invalid_config:
        service.analyze(PAPER, {"minimum_gap_target": 0})
    assert invalid_config.value.validation_errors[0]["field_path"] == "minimum_gap_target"
    with pytest.raises(ResearchInputValidationError) as incomplete:
        service.analyze({"paper_title": "not enough fields"})
    assert incomplete.value.validation_errors[0]["field_path"].startswith("paper_analyses.1.analysis.")
    assert provider.calls == []


def test_comparison_requires_two_and_reuses_analysis_results():
    with pytest.raises(ResearchInputValidationError):
        ComparisonService(FakeProvider("{}" )).compare([PAPER])
    with pytest.raises(ResearchInputValidationError):
        ComparisonService(FakeProvider("{}" )).compare([PAPER, {}])
    provider = FakeProvider(json.dumps({
        "research_domain": "field", "configuration_applied": ResearchGapConfig().model_dump(),
        "cross_paper_comparison": {"common_research_areas": [], "methodological_comparison": [], "contradictory_findings": []},
        "dimension_wise_analysis": [], "potential_research_gaps": [],
        "multi_dimensional_gaps": [], "proposed_research_opportunities": [],
        "gap_count_summary": {}, "novelty_verification_needed": [],
        "overall_conclusion": "limited evidence",
    }))
    with pytest.raises(ResearchInputValidationError, match="distinct"):
        ComparisonService(FakeProvider("{}")).compare([PAPER, PAPER])
    result = ComparisonService(provider).compare([
        {"metadata": {"analysis_id": "paper-id-1"}, "analysis": PAPER},
        {"metadata": {"analysis_id": "paper-id-2"}, "analysis": {**PAPER, "paper_title": "A different study"}},
    ])
    assert result.report.cross_paper_comparison.common_research_areas == []
    assert result.source_analysis_ids == ["paper-id-1", "paper-id-2"]
    from research_core.schemas.comparison import CrossPaperGapReport
    assert provider.calls[0][2]["response_schema"] is CrossPaperGapReport
    assert len(provider.calls) == 1
