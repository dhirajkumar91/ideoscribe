"""Paper-analysis input and result schemas."""

from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from .common import AnalysisMetadata, FlexibleOutput

Temperature = Annotated[float, Field(ge=0, le=2)]


class PaperAnalysisInput(BaseModel):
    document: str | Path
    model: str | None = None
    temperature: Temperature = 0.2


class PaperAnalysisData(FlexibleOutput):
    paper_title: str
    research_objectives: list[Any]
    problem_statement: str
    methodology: list[Any]
    algorithms: list[Any]
    datasets: list[Any]
    evaluation_metrics: list[Any]
    major_findings: list[Any]
    limitations: list[Any]
    unanswered_questions: list[Any]
    future_research_directions: list[Any]
    supporting_evidence: list[Any]


class PaperChunkExtraction(FlexibleOutput):
    """Intermediate structured extraction for one token-budgeted chunk batch of an oversized paper."""

    batch_index: int = 0
    sections: list[str] = Field(default_factory=list)
    page_numbers: list[int] = Field(default_factory=list)
    paper_title_mentions: list[str] = Field(default_factory=list)
    research_objectives: list[Any] = Field(default_factory=list)
    problem_statements: list[str] = Field(default_factory=list)
    methodology: list[Any] = Field(default_factory=list)
    algorithms: list[Any] = Field(default_factory=list)
    datasets: list[Any] = Field(default_factory=list)
    evaluation_metrics: list[Any] = Field(default_factory=list)
    major_findings: list[Any] = Field(default_factory=list)
    limitations: list[Any] = Field(default_factory=list)
    unanswered_questions: list[Any] = Field(default_factory=list)
    future_research_directions: list[Any] = Field(default_factory=list)
    supporting_evidence: list[Any] = Field(default_factory=list)
    references_cited: list[Any] = Field(default_factory=list)
    conflicting_or_uncertain_points: list[Any] = Field(default_factory=list)


class PaperAnalysisResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    metadata: AnalysisMetadata
    document_name: str
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    analysis: PaperAnalysisData
