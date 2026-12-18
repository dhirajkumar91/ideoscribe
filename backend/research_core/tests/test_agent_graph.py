import json

from research_core.agents.graph import create_research_agent
from research_core.agents.registry import ResearchTool, ResearchToolRegistry
from research_core.providers.llm.base import LLMResponse
from research_core.agents.runtime import ResearchAgentRuntime


class DecisionProvider:
    model = "test-model"

    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.prompts = []

    def generate(self, prompt, **kwargs):
        self.prompts.append(prompt)
        decision = self.decisions.pop(0)
        return LLMResponse(json.dumps(decision), "test-model", "mock")


def test_agent_observes_tool_result_before_final_answer():
    provider = DecisionProvider([
        {"action": "tool", "tool_name": "lookup", "arguments": {"paper_id": "p1"}, "user_status": "Reviewing the saved analysis."},
        {"action": "final", "response": "The paper uses a mixed-method design."},
    ])
    calls = []
    registry = ResearchToolRegistry([ResearchTool("lookup", "Retrieve paper analysis", lambda paper_id: calls.append(paper_id) or {"methodology": "mixed-method"})])
    graph = create_research_agent(provider, registry)
    events = list(ResearchAgentRuntime(graph).stream("How was it done?", context={"paper_ids": ["p1"]}, thread_id="conv-p1"))
    assert calls == ["p1"]
    assert "mixed-method" in provider.prompts[1]
    assert "The paper uses a mixed-method design." == "".join(e["data"]["content"] for e in events if e["event"] == "message_delta")
    assert any(event["event"] == "tool_result" for event in events)


def test_agent_iteration_limit_bounds_tool_loop():
    provider = DecisionProvider([{"action": "tool", "tool_name": "noop", "arguments": {}}] * 5)
    registry = ResearchToolRegistry([ResearchTool("noop", "No operation", lambda: "done")])
    graph = create_research_agent(provider, registry, max_iterations=2)
    events = list(ResearchAgentRuntime(graph).stream("do it", context={}, thread_id="limited"))
    assert len(provider.prompts) == 2
    final = [event for event in events if event["event"] == "message_complete"][-1]
    assert final["data"]["status"] == "iteration_limit"
