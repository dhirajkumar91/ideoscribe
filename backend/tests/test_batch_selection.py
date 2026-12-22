"""POST /api/processing/batch with documents chosen by the admin."""

from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import processing


@pytest.fixture
def api(monkeypatch):
    """The API with a fake library: ids in `pending` can be processed."""
    pending, processed = [], []

    def by_ids(ids):
        return [
            {"document_id": str(i), "file_path": "x.pdf", "title": "T"}
            for i in ids if str(i) in pending
        ]

    def process(document_id, **_):
        processed.append(document_id)
        return {"status": "completed"}

    monkeypatch.setattr(processing, "recover_stale_documents", lambda **_: 0)
    monkeypatch.setattr(processing, "get_pending_documents_by_ids", by_ids)
    monkeypatch.setattr(processing, "pause_if_embeddings_unavailable", lambda: False)
    monkeypatch.setattr(processing, "process_document", process)

    app = FastAPI()
    app.include_router(processing.router, prefix="/p")
    client = TestClient(app)
    yield client, pending, processed
    assert not processing.processing_lock.locked()


def start(client, ids):
    return client.post("/p/batch", json={"document_ids": ids})


def test_processes_only_the_selected_documents_once_in_order(api):
    client, pending, processed = api
    ids = [str(uuid4()) for _ in range(4)]
    pending.extend(ids)
    response = start(client, [ids[2], ids[0], ids[2]])
    assert response.json()["total"] == 2
    assert processed == [ids[2], ids[0]]


def test_documents_no_longer_pending_are_skipped_and_reported(api):
    client, pending, processed = api
    gone, waiting = str(uuid4()), str(uuid4())
    pending.append(waiting)
    body = start(client, [gone, waiting]).json()
    assert (body["total"], body["skipped"]) == (1, 1)
    assert processed == [waiting]


def test_refused_when_nothing_selected_is_pending(api):
    client, _, processed = api
    assert start(client, [str(uuid4())]).status_code == 409
    assert processed == []


def test_limit_is_enforced_by_the_server(api):
    client, pending, processed = api
    limit = client.get("/p/status").json()["max_batch_size"]
    ids = [str(uuid4()) for _ in range(limit + 1)]
    pending.extend(ids)
    response = start(client, ids)
    assert response.status_code == 400
    assert str(limit) in response.json()["detail"]
    assert processed == []
    assert start(client, ids[:limit]).json()["total"] == limit


def test_empty_selection_does_not_fall_back_to_all_pending(api):
    client, _, processed = api
    assert start(client, []).status_code == 400
    assert processed == []
