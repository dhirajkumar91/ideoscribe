"""Backup providers (Groq, OpenAI) only see the answer format in the prompt.

Their answers drift from it: another wrapper key, a sentence where a list was
asked for, code inside markdown fences, one bad item among good ones. Each
generator must still keep the usable part instead of failing the request.
"""

import json
from types import SimpleNamespace as NS

import pytest

from research_core.exceptions import AnalysisParsingError
from research_core.schemas.lifecycle import SolutionDesignData
from research_core.services.code_generation.code_repair_service import generate_repair_proposal
from research_core.services.hypothesis.service import HypothesisService
from research_core.services.methodology.service import MethodologyService
from research_core.services.model_management.architecture_generator import generate_architecture_candidates
from research_core.tests.test_phase4_model_workspace import _sample_spec
from research_core.utils.llm_output import strip_code_fences


class FakeLLM:
    def __init__(self, answer):
        self.text = answer if isinstance(answer, str) else json.dumps(answer)

    def generate(self, *_args, **_kwargs):
        return NS(text=self.text, provider="groq", model="backup")


def make_hypotheses(answer):
    return HypothesisService(FakeLLM(answer)).generate_hypotheses(
        project_id="proj-1",
        owner_id="owner-1",
        source_gap_id="gap-1",
        gap_title="Lexical shortcuts",
        gap_description="Models rely on lexical shortcuts.",
        count=3,
    )


def test_hypotheses_from_a_loosely_formatted_answer():
    results = make_hypotheses([
        {
            "title": "Acoustic cues",
            "hypothesis": "Adding prosody features reduces shortcut reliance.",
            "falsifiable_predictions": "WER drops on the adversarial split",
            "assumptions": "Prosody is recoverable; labels are clean",
            "variables": {"variable": "prosody", "role": "Independent variable"},
        },
        # Dropped: no claim to test.
        {"title": "Empty"},
    ])

    assert len(results) == 1
    first = results[0]
    assert first.hypothesis_statement == "Adding prosody features reduces shortcut reliance."
    assert first.expected_outcome == "WER drops on the adversarial split"
    assert first.assumptions == ["Prosody is recoverable", "labels are clean"]
    assert [v["name"] for v in first.measurable_variables] == ["prosody"]
    assert first.measurable_variables[0]["role"] == "independent"


def test_hypotheses_with_nothing_usable_is_a_parsing_error():
    with pytest.raises(AnalysisParsingError, match="None of the generated hypotheses"):
        make_hypotheses({"hypotheses": [{"title": "Empty"}]})
    with pytest.raises(AnalysisParsingError, match="no candidates"):
        make_hypotheses({"hypotheses": []})


def approved_solution():
    return SolutionDesignData(
        id="sol-1", project_id="proj-1", owner_id="owner-1", hypothesis_id="hyp-1",
        title="Hybrid acoustic model", model_strategy="custom_from_scratch",
        research_problem="Lexical shortcuts", proposed_approach="CNN front end with a transformer encoder.",
        technical_reasoning="Keeps acoustic detail.", evaluation_metrics=["WER"], status="approved",
    )


def test_methodology_from_a_wrapped_answer_with_missing_parts():
    answer = {"methodology": {
        "architecture": "CNN + transformer",
        "data_preprocessing": "Resample to 16 kHz; normalise loudness",
        "baselines": "Whisper-small",
        "hyperparameters": "lr 1e-4",
    }}
    result = MethodologyService(FakeLLM(answer)).generate_methodology(approved_solution())

    assert result.architecture_description == "CNN + transformer"
    assert result.data_preprocessing == ["Resample to 16 kHz", "normalise loudness"]
    assert result.baseline_methods == ["Whisper-small"]
    assert result.hyperparameters == {"summary": "lr 1e-4"}
    # Missing parts come from the approved design or are left for the researcher.
    assert result.proposed_method == "CNN front end with a transformer encoder."
    assert result.evaluation_metrics == ["WER"]
    assert result.training_strategy == "To be defined by the researcher."
    assert result.title == "Methodology: Hybrid acoustic model"


def make_architectures(answer, strategies):
    return generate_architecture_candidates(
        provider=FakeLLM(answer),
        hypothesis={"id": "hyp-1", "hypothesis_statement": "Custom improves tabular latency"},
        solution_design={"id": "sol-1", "model_strategy": strategies[0], "proposed_approach": "Custom MLP"},
        methodology={"id": "meth-1", "evaluation_metrics": ["f1_macro"]},
        requested_strategies=strategies,
    )


def test_architectures_keep_valid_candidates_and_normalise_strategy():
    good = {**_sample_spec(strategy="hybrid_architecture"), "model_strategy": "Hybrid Architecture"}
    answer = {"architectures": [
        {"architecture_spec": good, "implementation_complexity": "Moderate", "expected_advantages": "fast; small"},
        # Dropped: not a valid specification.
        {"architecture_spec": {"model_name": "Broken", "components": "none"}},
    ]}
    bundles = make_architectures(answer, ["custom_from_scratch", "hybrid_architecture"])

    assert len(bundles) == 1
    assert bundles[0].architecture_spec.model_strategy == "hybrid_architecture"
    assert bundles[0].implementation_complexity == "medium"
    assert bundles[0].expected_advantages == ["fast", "small"]


def test_architectures_with_nothing_valid_is_a_parsing_error():
    with pytest.raises(AnalysisParsingError, match="failed ArchitectureSpecification validation"):
        make_architectures([{"architecture_spec": {"model_name": "Broken"}}], ["custom_from_scratch"])


def test_code_fences_are_removed():
    assert strip_code_fences("```python\nx = 1\n```") == "x = 1"
    assert strip_code_fences("x = 1") == "x = 1"


def test_repair_keeps_valid_edits_and_unwraps_code():
    current = {"src/models/model.py": "x = 1\n", "src/train.py": "y = 2\n"}
    answer = {"changes": [
        {"path": "src/models/model.py", "new_content": "```python\nx = 2\n```", "reason": "fix"},
        # Dropped: not valid Python.
        {"file": "src/train.py", "content": "def broken(:"},
    ]}
    proposal = generate_repair_proposal(
        current_files=current,
        validation_report={"errors": [{"code": "syntax_error", "message": "bad"}]},
        architecture_spec=_sample_spec(),
        framework="pytorch",
        provider=FakeLLM(answer),
    )
    assert proposal["changed_files"] == ["src/models/model.py"]


def test_shapes_written_as_text_are_split_into_dimensions():
    from research_core.services.model_management.architecture_generator import _coerce_shape_list

    # A whole shape in one string otherwise reads as a rank-1 tensor and fails the rank check.
    assert _coerce_shape_list(["batch_size x 1 x waveform_length"]) == ["batch_size", 1, "waveform_length"]
    assert _coerce_shape_list(["batch_size x 64 x (waveform_length-4)"]) == ["batch_size", 64, "(waveform_length-4)"]
    assert _coerce_shape_list("(batch, 16)") == ["batch", 16]
    assert _coerce_shape_list(["batch", 16]) == ["batch", 16]
    assert _coerce_shape_list(["max_len"]) == ["max_len"]


def test_framework_aliases_match():
    from research_core.utils.frameworks import normalize_framework

    # The computer check records "torch"; designs and code say "pytorch".
    assert normalize_framework("torch") == normalize_framework("PyTorch") == "pytorch"
    assert normalize_framework("keras") == normalize_framework("tf") == "tensorflow"
    assert normalize_framework(None) == ""
