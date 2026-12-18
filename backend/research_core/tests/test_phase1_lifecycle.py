"""Phase 1 unit tests for Research Lifecycle services and LangGraph orchestration."""

from __future__ import annotations

import json
from typing import Any

import pytest

from research_core.agents.lifecycle_nodes import create_research_lifecycle_graph
from research_core.exceptions import AnalysisParsingError, ResearchInputValidationError
from research_core.ownership import OwnershipContext, OwnershipViolationError
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.schemas.lifecycle import SolutionDesignData
from research_core.services.gap_verification import GapVerificationService
from research_core.services.hypothesis import HypothesisService
from research_core.services.methodology import MethodologyService
from research_core.services.solution_design import SolutionDesignService


class _StubLLMProvider(LLMProvider):
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[str] = []

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        self.calls.append(str(prompt))
        payload = self._responses.pop(0)
        return LLMResponse(text=json.dumps(payload), model=model or "mock-gemini", provider="mock")


class _StubWebSearchService:
    def __init__(self, results: list[dict[str, Any]]) -> None:
        self.provider = "mock_tavily"
        self._results = results

    def search(self, query: str, *, max_results: int | None = None, cancel_event: Any | None = None) -> dict[str, Any]:
        return {
            "status": "succeeded" if self._results else "no_results",
            "query": query,
            "provider": self.provider,
            "result_count": len(self._results),
            "results": list(self._results),
        }


def test_gap_verification_with_supporting_contradicting_and_solved_evidence_provenance() -> None:
    llm = _StubLLMProvider([
        {
            "verification_status": "verified_open",
            "summary": "Literature shows mixed evidence and one paper proposing a partial benchmark.",
            "already_solved_papers": [],
            "evidence": [
                {
                    "source_title": "Sparse Attention Gaps in Clinical Time Series",
                    "source_identifier_or_url": "https://arxiv.org/abs/2501.00001",
                    "publication_date": "2025-01-10",
                    "evidence_type": "academic_literature",
                    "classification": "supporting",
                    "explanation": "Explicitly highlights irregular sampling degradation.",
                    "confidence": "high",
                    "limitations": "Focused only on ICU vitals.",
                },
                {
                    "source_title": "Unified Irregular Clinical Benchmarks",
                    "source_identifier_or_url": "https://example.org/unified-bench",
                    "publication_date": "2025-11-01",
                    "evidence_type": "external_web",
                    "classification": "potentially_solved",
                    "explanation": "Releases a benchmark and solver for irregular clinical events.",
                    "confidence": "medium",
                    "limitations": "Limited to two retrospective cohorts.",
                },
                {
                    "source_title": "Fabricated Hallucinated Paper",
                    "source_identifier_or_url": "https://fake.invalid/hallucination",
                    "evidence_type": "academic_literature",
                    "classification": "contradicting",
                    "explanation": "Should be stripped because it was never retrieved.",
                    "confidence": "low",
                    "limitations": "N/A",
                },
            ],
            "limitations": ["Two external providers returned partial coverage."],
            "novelty_verdict": "requires_further_verification",
        }
    ])

    lit_results = {
        "papers": [
            {
                "title": "Sparse Attention Gaps in Clinical Time Series",
                "source_url": "https://arxiv.org/abs/2501.00001",
                "published_date": "2025-01-10",
                "abstract": "Irregular clinical sequences remain poorly handled by fixed-step transformers.",
                "sources": ["arxiv"],
            }
        ],
        "errors": {},
    }
    web_results = [
        {
            "title": "Unified Irregular Clinical Benchmarks",
            "url": "https://example.org/unified-bench",
            "domain": "example.org",
            "snippet": "Evaluates continuous-time solvers on clinical trajectories.",
            "published_date": "2025-11-01",
        }
    ]

    service = GapVerificationService(
        llm,
        literature_search_fn=lambda _q, _limit: lit_results,
        web_search_service=_StubWebSearchService(web_results),
    )
    ctx = OwnershipContext(owner_id="user-1", project_id="proj-1", scope="project")
    report = service.verify(
        {
            "project_id": "proj-1",
            "gap_id": "gap-clinical-1",
            "gap_title": "Irregular clinical attention bottlenecks",
            "gap_description": "Fixed-stride self-attention degrades on sparsely sampled ICU telemetry.",
        },
        owner_id="user-1",
        ownership_context=ctx,
    )

    assert len(report.evidence) == 2
    assert report.supporting_count == 1
    assert report.potentially_solved_count == 1
    assert "Unified Irregular Clinical Benchmarks" in report.already_solved_papers
    assert report.verification_status == "partially_addressed"
    assert report.novelty_verdict == "challenged_by_literature"
    assert all(ev.retrieval_date for ev in report.evidence)
    assert all("fake.invalid" not in ev.source_identifier_or_url for ev in report.evidence)


def test_gap_verification_never_declares_novelty_on_empty_search_results() -> None:
    llm = _StubLLMProvider([])
    service = GapVerificationService(
        llm,
        literature_search_fn=lambda _q, _limit: {"papers": [], "errors": {}},
        web_search_service=_StubWebSearchService([]),
    )
    report = service.verify(
        {
            "project_id": "proj-1",
            "gap_id": "gap-empty",
            "gap_title": "Obscure zero-result gap",
            "gap_description": "Searching yields nothing.",
        },
        owner_id="user-1",
    )

    assert llm.calls == []
    assert report.verification_status == "inconclusive"
    assert report.novelty_verdict == "insufficient_search_evidence"
    assert any("must not be treated as proof" in note for note in report.limitations)


def test_hypothesis_creation_generation_and_updates() -> None:
    llm = _StubLLMProvider([
        {
            "hypotheses": [
                {
                    "title": "Continuous-time decay improves F1",
                    "problem_statement": "Fixed-step windows lose inter-arrival timing cues.",
                    "hypothesis_statement": "Adding continuous elapsed-time kernel decay improves macro-F1 over fixed-step self-attention.",
                    "expected_outcome": "Macro-F1 increases by at least 3 percentage points under irregular masking.",
                    "measurable_variables": [{"name": "irregular_mask_ratio", "role": "independent", "metric": "proportion"}],
                    "assumptions": ["Timestamps are accurately recorded in UTC"],
                    "validation_criteria": ["Compare against standard transformer under 70% missingness"],
                }
            ]
        }
    ])
    service = HypothesisService(llm)
    ctx = OwnershipContext(owner_id="user-1", project_id="proj-1", scope="project")

    generated = service.generate_hypotheses(
        project_id="proj-1",
        owner_id="user-1",
        source_gap_id="gap-1",
        gap_title="Timing loss in irregular data",
        gap_description="Irregular data drops timing intervals.",
        ownership_context=ctx,
    )
    assert len(generated) == 1
    assert generated[0].status == "proposed"
    assert generated[0].measurable_variables[0]["name"] == "irregular_mask_ratio"

    approved = service.apply_update(
        generated[0],
        {"status": "approved", "review_notes": "Validated variables for benchmark protocol"},
        ownership_context=ctx,
    )
    assert approved.status == "approved"
    assert approved.review_notes == "Validated variables for benchmark protocol"


def test_solution_design_supports_all_three_strategies_and_enforces_pretrained_justification() -> None:
    llm = _StubLLMProvider([
        {
            "solutions": [
                {
                    "title": "Continuous ODE-Attention From Scratch",
                    "model_strategy": "custom_from_scratch",
                    "pretrained_justification": "",
                    "research_problem": "Irregular interval encoding",
                    "proposed_approach": "Neural ODE hidden evolution between sparse observations",
                    "technical_reasoning": "Models exact continuous inter-arrival intervals natively",
                    "expected_advantages": ["No discretization error"],
                    "limitations": ["Higher sequential solver runtime"],
                    "implementation_complexity": "high",
                    "dataset_requirements": ["Timestamped multivariate clinical sequences"],
                    "computational_requirements": {"gpu_memory_gb": 16},
                    "evaluation_metrics": ["AUROC", "Macro-F1"],
                    "relevant_literature": ["Latent ODEs (Rubanova et al.)"],
                    "unresolved_questions": ["Stability beyond 48h horizons"],
                },
                {
                    "title": "Hybrid Temporal Conv + Decay Attention",
                    "model_strategy": "hybrid_architecture",
                    "pretrained_justification": "",
                    "research_problem": "Irregular interval encoding",
                    "proposed_approach": "Causal local CNN + elapsed-time attention head",
                    "technical_reasoning": "Combines parallel convolutions with continuous decay biases",
                    "expected_advantages": ["Parallelizable training"],
                    "limitations": ["Approximates long-range ODE dynamics"],
                    "implementation_complexity": "medium",
                    "dataset_requirements": ["Timestamped clinical sequences"],
                    "computational_requirements": {"gpu_memory_gb": 8},
                    "evaluation_metrics": ["AUROC", "Macro-F1"],
                    "relevant_literature": ["mTAND"],
                    "unresolved_questions": ["Sensitivity to batch padding ratios"],
                },
                {
                    "title": "Adapted Time-Series Foundation Backbone",
                    "model_strategy": "pretrained_adaptation",
                    "pretrained_justification": "Transfer priors stabilize rare-event clinical heads when labeled cohort size < 1k trajectories.",
                    "research_problem": "Irregular interval encoding",
                    "proposed_approach": "Continuous-time adapter prefix before frozen pretrained encoder",
                    "technical_reasoning": "Preserves general temporal representations while adapting to irregular events",
                    "expected_advantages": ["Low-data sample efficiency"],
                    "limitations": ["Pretraining domain mismatch must be ablated against scratch baseline"],
                    "implementation_complexity": "medium",
                    "dataset_requirements": ["Cohort clinical events"],
                    "computational_requirements": {"gpu_memory_gb": 24},
                    "evaluation_metrics": ["AUROC", "Calibration ECE"],
                    "relevant_literature": ["MOMENT benchmark"],
                    "unresolved_questions": ["Zero-shot vs fine-tuned calibration shift"],
                },
            ]
        }
    ])

    hyp_service = HypothesisService()
    hyp = hyp_service.create_hypothesis(
        {
            "project_id": "proj-1",
            "source_gap_id": "gap-1",
            "title": "Elapsed time hypothesis",
            "problem_statement": "Timing intervals lost",
            "hypothesis_statement": "Elapsed time decay helps",
            "expected_outcome": "+3 F1",
            "validation_criteria": ["Abation test"],
        },
        owner_id="user-1",
    )

    design_service = SolutionDesignService(llm)
    designs = design_service.generate_solutions(hyp, domain_id="ml_research")
    assert [d.model_strategy for d in designs] == [
        "custom_from_scratch",
        "hybrid_architecture",
        "pretrained_adaptation",
    ]
    assert designs[2].pretrained_justification

    # Manual creation without justification for pretrained_adaptation must fail validation
    with pytest.raises(ResearchInputValidationError, match="Invalid solution design"):
        design_service.create_solution(
            {
                "project_id": "proj-1",
                "hypothesis_id": "hyp-1",
                "title": "Unjustified Fine-Tune",
                "model_strategy": "pretrained_adaptation",
                "pretrained_justification": "   ",
                "research_problem": "Test",
                "proposed_approach": "Fine-tune BERT",
                "technical_reasoning": "Default",
                "limitations": ["None tested"],
            },
            owner_id="user-1",
        )

    # Pretrained output from LLM lacking justification must raise AnalysisParsingError
    bad_llm = _StubLLMProvider([
        {
            "solutions": [
                {
                    "title": "Unjustified Pretrained",
                    "model_strategy": "pretrained_adaptation",
                    "pretrained_justification": "",
                    "research_problem": "Problem",
                    "proposed_approach": "Approach",
                    "technical_reasoning": "Reasoning",
                    "limitations": ["Limit"],
                }
            ]
        }
    ])
    with pytest.raises(AnalysisParsingError, match="pretrained_justification"):
        SolutionDesignService(bad_llm).generate_solutions(hyp)


def test_methodology_requires_approved_solution_and_tracks_versions() -> None:
    solution = SolutionDesignData(
        id="sol-1",
        project_id="proj-1",
        owner_id="user-1",
        hypothesis_id="hyp-1",
        title="Custom ODE-Attention",
        model_strategy="custom_from_scratch",
        research_problem="Irregular intervals",
        proposed_approach="ODE attention blocks",
        technical_reasoning="Exact continuous dynamics",
        limitations=["Step-size sensitivity"],
        status="proposed",
    )

    llm = _StubLLMProvider([
        {
            "title": "Experimental Protocol v1",
            "architecture_description": "3-layer continuous ODE-attention encoder with linear classifier.",
            "component_descriptions": [{"name": "ODEBlock", "purpose": "Latent state evolution"}],
            "data_preprocessing": ["Z-score normalize numeric channels per train split"],
            "dataset_split_strategy": "Patient-stratified 70/15/15 split",
            "baseline_methods": ["GRU-D", "Standard Transformer"],
            "proposed_method": "Continuous-time ODE-Attention",
            "training_strategy": "AdamW with cosine annealing over 50 epochs and gradient clipping",
            "hyperparameters": {"lr": 0.001, "batch_size": 32},
            "evaluation_metrics": ["AUROC", "Macro-F1"],
            "ablation_studies": ["Remove ODE decay term"],
            "reproducibility_requirements": ["Fixed seeds [42, 43, 44]"],
            "expected_computational_resources": {"gpu": "1x A10G 24GB", "estimated_hours": 4},
        }
    ])
    meth_service = MethodologyService(llm)

    with pytest.raises(ResearchInputValidationError, match="approved"):
        meth_service.generate_methodology(solution)

    approved_solution = solution.model_copy(update={"status": "approved"})
    v1 = meth_service.generate_methodology(approved_solution)
    assert v1.version == 1
    assert v1.version_history == []
    assert v1.baseline_methods == ["GRU-D", "Standard Transformer"]

    v2 = meth_service.apply_update(
        v1,
        {"hyperparameters": {"lr": 0.0005, "batch_size": 64}, "change_summary": "Reduced LR after warmup"},
    )
    assert v2.version == 2
    assert len(v2.version_history) == 1
    assert v2.version_history[0]["version"] == 1
    assert v2.version_history[0]["hyperparameters"] == {"lr": 0.001, "batch_size": 32}


def test_ownership_blocks_general_scope_and_cross_user_access() -> None:
    general_ctx = OwnershipContext(owner_id="user-1", scope="general")
    service = HypothesisService()
    with pytest.raises(OwnershipViolationError, match="General scope"):
        service.create_hypothesis(
            {
                "project_id": "proj-1",
                "source_gap_id": "gap-1",
                "title": "Blocked general",
                "problem_statement": "p",
                "hypothesis_statement": "h",
                "expected_outcome": "o",
                "validation_criteria": ["c"],
            },
            owner_id="user-1",
            ownership_context=general_ctx,
        )

    other_user_ctx = OwnershipContext(owner_id="user-2", project_id="proj-1", scope="project")
    with pytest.raises(OwnershipViolationError, match="Owner mismatch"):
        service.create_hypothesis(
            {
                "project_id": "proj-1",
                "source_gap_id": "gap-1",
                "title": "Cross user",
                "problem_statement": "p",
                "hypothesis_statement": "h",
                "expected_outcome": "o",
                "validation_criteria": ["c"],
            },
            owner_id="user-1",
            ownership_context=other_user_ctx,
        )


def test_langgraph_lifecycle_pauses_for_review_and_completes_on_approval() -> None:
    llm = _StubLLMProvider([
        # 1. Gap verification response
        {
            "verification_status": "verified_open",
            "summary": "Open gap confirmed with retrieved paper.",
            "already_solved_papers": [],
            "evidence": [
                {
                    "source_title": "Paper A",
                    "source_identifier_or_url": "https://arxiv.org/abs/1",
                    "evidence_type": "academic_literature",
                    "classification": "supporting",
                    "explanation": "Supports open gap.",
                    "confidence": "high",
                    "limitations": "Small dataset.",
                }
            ],
            "limitations": [],
            "novelty_verdict": "requires_further_verification",
        },
        # 2. Hypothesis generation response
        {
            "hypotheses": [
                {
                    "title": "H1",
                    "problem_statement": "Prob",
                    "hypothesis_statement": "Hyp stmt",
                    "expected_outcome": "Out",
                    "measurable_variables": ["accuracy"],
                    "assumptions": ["iid"],
                    "validation_criteria": ["p < 0.05"],
                }
            ]
        },
        # 3. Solution design response
        {
            "solutions": [
                {
                    "title": "Custom Net",
                    "model_strategy": "custom_from_scratch",
                    "pretrained_justification": "",
                    "research_problem": "Prob",
                    "proposed_approach": "Custom layers",
                    "technical_reasoning": "Domain inductive bias",
                    "expected_advantages": ["interpretable"],
                    "limitations": ["needs tuning"],
                    "implementation_complexity": "medium",
                    "dataset_requirements": ["csv"],
                    "computational_requirements": {"gpu": "1"},
                    "evaluation_metrics": ["accuracy"],
                    "relevant_literature": [],
                    "unresolved_questions": ["scale"],
                }
            ]
        },
        # 4. Methodology response
        {
            "title": "M1",
            "architecture_description": "Custom net arch",
            "component_descriptions": [{"name": "Block1"}],
            "data_preprocessing": ["normalize"],
            "dataset_split_strategy": "80/10/10",
            "baseline_methods": ["Linear baseline"],
            "proposed_method": "Custom Net",
            "training_strategy": "SGD",
            "hyperparameters": {"lr": 0.01},
            "evaluation_metrics": ["accuracy"],
            "ablation_studies": ["without Block1"],
            "reproducibility_requirements": ["seed=42"],
            "expected_computational_resources": {"cpu": 4},
        },
    ])

    gap_svc = GapVerificationService(
        llm,
        literature_search_fn=lambda _q, _n: {
            "papers": [{"title": "Paper A", "source_url": "https://arxiv.org/abs/1", "abstract": "Gap noted"}],
            "errors": {},
        },
        web_search_service=_StubWebSearchService([]),
    )
    graph = create_research_lifecycle_graph(
        gap_verification_service=gap_svc,
        hypothesis_service=HypothesisService(llm),
        solution_design_service=SolutionDesignService(llm),
        methodology_service=MethodologyService(llm),
    )

    # First run stops after hypothesis generation for researcher approval (NOT autonomous!)
    stage1 = graph.invoke(
        {
            "owner_id": "user-1",
            "project_id": "proj-1",
            "scope": "project",
            "gap_payload": {"gap_id": "g1", "gap_title": "Gap 1", "gap_description": "Desc 1"},
        }
    )
    assert stage1["status"] == "awaiting_researcher_review"
    assert stage1["stage"] == "hypothesis_review"
    assert len(stage1["hypotheses"]) == 1
    assert stage1.get("solution_designs") is None
    assert any(ev["event"] == "tool_result" and ev["data"]["tool"] == "gap_verification" for ev in stage1["events"])

    # Second run resumes with approved hypothesis -> stops before methodology until researcher approves solution
    approved_hyp = {**stage1["hypotheses"][0], "id": "hyp-1", "status": "approved"}
    stage2 = graph.invoke(
        {
            "owner_id": "user-1",
            "project_id": "proj-1",
            "scope": "project",
            "gap_payload": stage1["gap_payload"],
            "verification_report": stage1["verification_report"],
            "approved_hypothesis": approved_hyp,
            "hypothesis_review_status": "approved",
        }
    )
    assert stage2["status"] == "awaiting_researcher_review"
    assert stage2["stage"] == "solution_review"
    assert len(stage2["solution_designs"]) == 1
    assert stage2.get("methodology") is None

    # Third run resumes with approved solution -> generates methodology and completes
    approved_sol = {**stage2["solution_designs"][0], "id": "sol-1", "status": "approved"}
    stage3 = graph.invoke(
        {
            "owner_id": "user-1",
            "project_id": "proj-1",
            "scope": "project",
            "gap_payload": stage1["gap_payload"],
            "verification_report": stage1["verification_report"],
            "approved_hypothesis": approved_hyp,
            "hypothesis_review_status": "approved",
            "approved_solution": approved_sol,
            "solution_review_status": "approved",
        }
    )
    assert stage3["status"] == "completed"
    assert stage3["stage"] == "methodology_ready"
    assert stage3["methodology"]["version"] == 1
