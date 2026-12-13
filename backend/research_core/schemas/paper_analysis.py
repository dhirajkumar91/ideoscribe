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


class PaperAnalysisResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    metadata: AnalysisMetadata
    document_name: str
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    analysis: PaperAnalysisData
