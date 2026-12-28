"""Chat paper cards hand a library PDF to "Find gaps" and projects."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from api.routes import search as search_route


@pytest.fixture
def library_pdf(tmp_path, monkeypatch):
    path = tmp_path / "stored.pdf"
    path.write_bytes(b"%PDF-1.7 test")
    documents = {
        "d1": {"document_id": "d1", "file_path": str(path), "title": "Speech: a study / 2024",
               "original_filename": "Speech study.pdf", "processing_status": "completed"},
        "d2": {"document_id": "d2", "file_path": str(path), "title": "Still processing",
               "original_filename": "x.pdf", "processing_status": "processing"},
        "d3": {"document_id": "d3", "file_path": str(tmp_path / "gone.pdf"), "title": "Gone",
               "original_filename": "gone.pdf", "processing_status": "completed"},
    }
    monkeypatch.setattr(search_route, "get_document_for_processing", documents.get)
    return {"path": path, "documents": documents}


def test_a_signed_in_user_gets_the_pdf_with_its_name(library_pdf):
    response = search_route.library_pdf("d1", client_id="u1")
    assert response.status_code == 200
    assert response.body == b"%PDF-1.7 test"
    assert response.media_type == "application/pdf"
    assert 'filename="Speech study.pdf"' in response.headers["content-disposition"]
    assert "filename*=UTF-8''Speech%20study.pdf" in response.headers["content-disposition"]


def test_a_stored_name_without_pdf_extension_is_named_after_the_title(library_pdf):
    library_pdf["documents"]["d1"]["original_filename"] = "download"
    response = search_route.library_pdf("d1", client_id="u1")
    assert 'filename="Speech a study  2024.pdf"' in response.headers["content-disposition"]


@pytest.mark.parametrize(("client_id", "document_id", "status"), [
    (None, "d1", 401),     # guests have no paper tools
    ("u1", "nope", 404),   # not in the library
    ("u1", "d2", 404),     # not processed yet
    ("u1", "d3", 404),     # file missing on disk
])
def test_what_cannot_be_handed_over(library_pdf, client_id, document_id, status):
    with pytest.raises(HTTPException) as caught:
        search_route.library_pdf(document_id, client_id=client_id)
    assert caught.value.status_code == status


def test_pdfs_over_the_tools_limit_are_refused(library_pdf, monkeypatch):
    monkeypatch.setattr(search_route, "MAX_HANDOFF_PDF_BYTES", 4)
    with pytest.raises(HTTPException) as caught:
        search_route.library_pdf("d1", client_id="u1")
    assert caught.value.status_code == 413
