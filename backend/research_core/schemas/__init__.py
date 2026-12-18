"""Pydantic schemas owned by the research core."""

from .common import AnalysisMetadata, ProviderMetadata
from .paper_analysis import PaperAnalysisData, PaperAnalysisInput, PaperAnalysisResult
from .comparison import ComparisonInput, ComparisonResult, ResearchGapResult
from .research_gap import ResearchGapConfig

__all__ = ["AnalysisMetadata", "ProviderMetadata", "PaperAnalysisData", "PaperAnalysisInput", "PaperAnalysisResult", "ComparisonInput", "ComparisonResult", "ResearchGapResult", "ResearchGapConfig"]
