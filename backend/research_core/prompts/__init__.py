"""Original TopicDoc Finder analysis prompts."""

from .paper_analysis import PAPER_ANALYSIS_PROMPT
from .gap_analysis import SINGLE_PAPER_GAP_PROMPT
from .cross_paper_analysis import CROSS_PAPER_PROMPT_TEMPLATE

__all__ = ["PAPER_ANALYSIS_PROMPT", "SINGLE_PAPER_GAP_PROMPT", "CROSS_PAPER_PROMPT_TEMPLATE"]
