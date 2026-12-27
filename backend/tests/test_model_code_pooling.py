"""Generated PyTorch models pool over the right axis for each tensor layout."""

import pytest

from research_core.services.code_generation.model_code_generator import _render_pytorch_model

torch = pytest.importorskip("torch")


def _build(components):
    source = _render_pytorch_model("Net", {"model_name": "Net"}, components)
    namespace: dict = {}
    exec(compile(source, "model.py", "exec"), namespace)  # noqa: S102 - our own generated source
    return namespace["Net"]()


def test_pooling_after_a_transformer_averages_the_sequence_not_the_features():
    model = _build([
        {"component_id": "emb", "category": "embedding", "config": {"num_embeddings": 50, "embedding_dim": 32}},
        {"component_id": "enc", "category": "transformer_block", "config": {"d_model": 32, "num_heads": 4}},
        {"component_id": "pool", "category": "pooling"},
        {"component_id": "norm", "category": "normalization", "config": {"normalized_shape": 32}},
        {"component_id": "head", "category": "classification_head", "config": {"in_features": 32, "num_classes": 2}},
    ])
    out = model(torch.randint(0, 50, (4, 10)))
    assert tuple(out.shape) == (4, 2)


def test_pooling_after_a_convolution_averages_the_length():
    model = _build([
        {"component_id": "conv", "category": "convolution", "registry_key": "conv1d",
         "config": {"in_channels": 1, "out_channels": 8, "kernel_size": 3}},
        {"component_id": "pool", "category": "pooling"},
        {"component_id": "head", "category": "classification_head", "config": {"in_features": 8, "num_classes": 2}},
    ])
    out = model(torch.randn(4, 1, 100))
    assert tuple(out.shape) == (4, 2)
