"""Framework-backed research agent orchestration."""

from .architecture_design import ArchitectureWorkspaceGraphState, make_architecture_design_node
from .architecture_review import make_architecture_review_node
from .architecture_selection import create_architecture_workspace_graph, make_architecture_selection_node
from .code_generation import CodeWorkspaceGraphState, make_code_generation_node
from .code_review import create_code_workspace_graph, make_code_review_node
from .execution_approval import make_execution_approval_node
from .execution_preflight import ExecutionWorkspaceGraphState, make_execution_preflight_node
from .execution_status import create_execution_workspace_graph, make_execution_status_node
from .execution_submission import make_execution_submission_node
from .graph import AgentDecision, create_research_agent
from .lifecycle_nodes import (
    ResearchLifecycleGraphState,
    create_research_lifecycle_graph,
    make_gap_verification_node,
    make_hypothesis_generation_node,
    make_methodology_generation_node,
    make_solution_design_node,
)
from .manuscript_nodes import (
    ManuscriptGraphState,
    make_citation_validation_node,
    make_claim_validation_node,
    make_evidence_aggregation_node,
    make_figure_table_generation_node,
    make_manuscript_context_retrieval_node,
    make_manuscript_export_node,
    make_manuscript_review_node,
    make_outline_generation_node,
    make_section_generation_node,
)
from .registry import ResearchTool, ResearchToolRegistry
from .runtime import ResearchAgentRuntime

__all__ = [
    "AgentDecision",
    "ResearchAgentRuntime",
    "ResearchLifecycleGraphState",
    "ResearchTool",
    "ResearchToolRegistry",
    "create_research_agent",
    "create_research_lifecycle_graph",
    "make_gap_verification_node",
    "make_hypothesis_generation_node",
    "make_methodology_generation_node",
    "make_solution_design_node",
]
