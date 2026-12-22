"""The ranking model: order of scores and use of the cores (no download)."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np

from retrieval import reranker


def _model():
    """CrossEncoderModel with a stand-in network: score = number of tokens."""
    model = object.__new__(reranker.CrossEncoderModel)
    model._tokenizer = SimpleNamespace(encode_batch=lambda pairs: [
        SimpleNamespace(ids=[1] * len(text), attention_mask=[1] * len(text), type_ids=[0] * len(text))
        for _, text in pairs
    ])
    model._input_names = {"input_ids", "attention_mask"}

    def run(_outputs, inputs):
        assert set(inputs) == {"input_ids", "attention_mask"}
        assert inputs["input_ids"].dtype == np.int64
        return [np.array([[float(inputs["input_ids"].shape[1])]])]

    model._session = SimpleNamespace(run=run)
    model._pool = ThreadPoolExecutor(4)
    return model


def test_scores_keep_the_order_of_the_texts():
    texts = ["a" * length for length in (5, 1, 9, 3, 7, 2)]
    assert _model().predict([("question", text) for text in texts]) == [5, 1, 9, 3, 7, 2]


def test_candidates_are_ranked_by_score(monkeypatch):
    monkeypatch.setattr(reranker, "_model", _model())
    chunks = [{"chunk_id": name, "content": text} for name, text in (("short", "ab"), ("long", "abcdef"))]
    ranked = reranker.rerank_chunks("question", chunks)
    assert [(item["chunk_id"], item["reranker_rank"]) for item in ranked] == [("long", 1), ("short", 2)]
    assert "reranker_score" not in chunks[0]
