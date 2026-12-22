"""File storage: local folders and Cloudflare R2 (an in-memory bucket here)."""

import base64
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.response import StreamingBody
from fastapi import HTTPException

import file_storage
from ingestion.figures import config as figure_config

DOC_ID = "0a6e0f4c-7f1c-4b5e-9a57-3f5b2a1c9d10"
PDF = b"%PDF-1.7 one"


class FakeBucket:
    """The S3 calls used by file_storage, kept in memory."""

    def __init__(self):
        self.files = {}
        self.offline = False

    def _get(self, key, operation):
        if self.offline:
            raise EndpointConnectionError(endpoint_url="https://r2.test")
        if key not in self.files:
            code = "404" if operation == "HeadObject" else "NoSuchKey"
            raise ClientError({"Error": {"Code": code}}, operation)
        return self.files[key]

    def head_object(self, Bucket, Key):
        data, metadata = self._get(Key, "HeadObject")
        return {"ContentLength": len(data), "Metadata": metadata}

    def get_object(self, Bucket, Key):
        data, _ = self._get(Key, "GetObject")
        return {"Body": StreamingBody(io.BytesIO(data), len(data))}

    def put_object(self, Bucket, Key, Body, ContentType, ContentMD5, Metadata):
        data = Body.read()
        assert base64.b64encode(hashlib.md5(data).digest()).decode() == ContentMD5
        self.files[Key] = (data, Metadata)

    def delete_object(self, Bucket, Key):
        self.files.pop(Key, None)

    def get_paginator(self, _name):
        def paginate(Bucket, Prefix):
            keys = [key for key in self.files if key.startswith(Prefix)]
            return [{"Contents": [{"Key": key}]} for key in keys] or [{}]

        return SimpleNamespace(paginate=paginate)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(file_storage, "PAPERS_DIR", tmp_path / "papers")
    monkeypatch.setattr(figure_config, "FIGURE_STORAGE_DIR", tmp_path / "figures")
    monkeypatch.setenv("RESEARCH_WORKSPACE_STORAGE_DIR", str(tmp_path / "workspace"))
    return tmp_path


@pytest.fixture
def bucket(folders, monkeypatch):
    fake = FakeBucket()
    monkeypatch.setenv("STORAGE_MODE", "r2")
    monkeypatch.setattr(file_storage, "_r2_storage", file_storage.R2Storage(fake, "test"))
    return fake


@pytest.fixture(params=["local", "r2"])
def either_mode(request):
    request.getfixturevalue("folders" if request.param == "local" else "bucket")
    return request.param


def _save(folders, content, filename="Paper.pdf"):
    source = folders / "incoming.part"
    source.write_bytes(content)
    return file_storage.save_new_file(
        "papers", filename, source, hashlib.sha256(content).hexdigest()
    )


# --------------------------------------------------
# Same behaviour in both modes
# --------------------------------------------------


def test_save_read_size_delete(either_mode):
    name = file_storage.save_bytes("figures/a.png", b"png")
    assert file_storage.exists(name)
    assert file_storage.size(name) == 3
    assert file_storage.read_bytes(name) == b"png"
    file_storage.delete(name)
    file_storage.delete(name)
    assert not file_storage.exists(name)
    with pytest.raises(FileNotFoundError):
        file_storage.read_bytes(name)
    with pytest.raises(FileNotFoundError):
        file_storage.size(name)


def test_different_pdf_with_same_name_is_never_overwritten(either_mode, folders):
    assert _save(folders, PDF) == "papers/Paper.pdf"
    assert _save(folders, b"%PDF-1.7 two") == "papers/Paper_2.pdf"
    assert _save(folders, PDF) == "papers/Paper.pdf"
    assert file_storage.read_bytes("papers/Paper.pdf") == PDF


@pytest.mark.parametrize("name", [
    "../secret.pdf", "papers/../secret.pdf", "papers/..", "papers/a/b.pdf",
    "papers\\a.pdf", "papers/C:a.pdf", "other/a.pdf", "papers/", "", None,
])
def test_unsafe_names_are_rejected(either_mode, name):
    assert not file_storage.is_stored_name(name)
    with pytest.raises(ValueError):
        file_storage.save_bytes(name, b"x")
    with pytest.raises(ValueError):
        file_storage.delete(name)


def test_title_starting_with_a_dot_is_a_valid_name():
    assert file_storage.stored_name("papers", ".NET_testing.pdf") == "papers/.NET_testing.pdf"


def test_figures_are_replaced_per_document(either_mode):
    from ingestion.figures import storage

    other = DOC_ID.replace("0a6e", "1b7f")
    for document in (DOC_ID, other):
        storage.write_figure(storage.figure_filename(document, 1, 1), b"png")
    assert storage.delete_document_figures(DOC_ID) == 1
    assert file_storage.names_starting_with("figures/") == [f"figures/{other}_p1_fig1.png"]


def test_uploaded_pdf_is_stored_once_under_its_hash(either_mode):
    from adapters.storage.research_documents import store_research_pdf

    digest = hashlib.sha256(PDF).hexdigest()
    assert store_research_pdf("a.pdf", PDF) == (f"workspace/{digest}.pdf", digest)
    assert store_research_pdf("b.pdf", PDF) == (f"workspace/{digest}.pdf", digest)
    assert file_storage.read_bytes(f"workspace/{digest}.pdf") == PDF


# --------------------------------------------------
# Values from the database
# --------------------------------------------------


def test_old_absolute_paths_keep_working_locally(folders):
    _save(folders, PDF)
    here = str(folders / "papers" / "Paper.pdf")
    assert file_storage.resolve(here) == here
    assert file_storage.resolve(r"C:\old-folder\downloads\Paper.pdf") == here
    assert file_storage.resolve("papers/Paper.pdf") == here
    assert file_storage.resolve(r"C:\old\Missing.pdf") == r"C:\old\Missing.pdf"


def test_old_windows_path_is_found_in_r2(bucket, folders):
    _save(folders, PDF)
    assert file_storage.resolve(r"C:\old-folder\downloads\Paper.pdf") == "papers/Paper.pdf"
    with file_storage.LocalFiles() as files:
        assert files.path(r"C:\old-folder\downloads\Paper.pdf").read_bytes() == PDF


def test_local_files_are_used_directly_and_kept(folders):
    _save(folders, PDF)
    with file_storage.LocalFiles() as files:
        path = files.path("papers/Paper.pdf")
        assert path == folders / "papers" / "Paper.pdf"
    assert path.exists()


def test_r2_files_are_temporary_and_fetched_once(bucket, folders):
    _save(folders, PDF)
    with file_storage.LocalFiles() as files:
        path = files.path("papers/Paper.pdf")
        assert path.name == "Paper.pdf"
        bucket.files.clear()
        assert files.path("papers/Paper.pdf") == path
    assert not path.exists()
    assert not (folders / "papers").exists()


# --------------------------------------------------
# Problems
# --------------------------------------------------


def test_r2_offline_is_a_storage_error(bucket):
    bucket.offline = True
    with pytest.raises(file_storage.StorageError, match="could not be reached"):
        file_storage.exists("papers/a.pdf")


def test_missing_settings_are_named_without_values(monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "r2")
    monkeypatch.setattr(file_storage, "_r2_storage", None)
    for name in ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_ENDPOINT_URL"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "very-secret")
    with pytest.raises(file_storage.StorageError) as caught:
        file_storage.check_settings()
    assert "R2_ACCOUNT_ID" in str(caught.value)
    assert "very-secret" not in str(caught.value)


def test_unknown_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "dropbox")
    with pytest.raises(file_storage.StorageError, match="dropbox"):
        file_storage.check_settings()


# --------------------------------------------------
# Features
# --------------------------------------------------


@pytest.mark.parametrize("mode", ["local", "r2"])
def test_download_stores_the_pdf_and_registers_the_short_name(mode, request, folders, monkeypatch):
    from discovery import downloader

    if mode == "r2":
        request.getfixturevalue("bucket")
    parts = folders / "parts"
    parts.mkdir()

    def download(_url, path):
        path.write_bytes(PDF)
        return hashlib.sha256(PDF).hexdigest()

    registered = {}
    monkeypatch.setattr(downloader, "DOWNLOAD_DIR", parts)
    monkeypatch.setattr(downloader, "find_existing_document", lambda **_: None)
    monkeypatch.setattr(downloader, "download_pdf_to_temp", download)
    monkeypatch.setattr(
        downloader, "save_document_metadata",
        lambda **values: registered.update(values) or {"status": "saved", "document_id": "1"},
    )

    result = downloader.download_and_register_paper(
        {"title": "My paper", "pdf_url": "https://example.org/a.pdf"}
    )

    assert (result["status"], result["filename"]) == ("saved", "My_paper.pdf")
    assert registered["file_path"] == "papers/My_paper.pdf"
    assert file_storage.read_bytes("papers/My_paper.pdf") == PDF
    assert list(parts.iterdir()) == []


def test_processing_reads_from_r2_and_cleans_up(bucket, folders, monkeypatch):
    from ingestion import pipeline

    _save(folders, PDF)
    seen = []
    monkeypatch.setattr(pipeline, "claim_document_for_processing", lambda _id: True)
    statuses = []
    monkeypatch.setattr(
        pipeline, "update_document_processing_status", lambda **values: statuses.append(values)
    )

    def process_pdf(path):
        seen.append(Path(path))
        assert Path(path).read_bytes() == PDF
        raise RuntimeError("stop here")

    monkeypatch.setattr(pipeline, "process_pdf", process_pdf)
    with pytest.raises(RuntimeError, match="stop here"):
        pipeline.process_document("1", "papers/Paper.pdf")
    assert not seen[0].exists()

    with pytest.raises(FileNotFoundError):
        pipeline.process_document("1", "papers/Missing.pdf")
    assert statuses[-1]["status"] == "failed"
    assert "not found" in statuses[-1]["processing_error"]


def test_figure_image_is_served_from_r2(bucket, monkeypatch):
    from api.routes import figures

    name = f"{DOC_ID}_p1_fig1.png"
    monkeypatch.setattr(figures, "get_figure", lambda _id: {"image_path": name})
    with pytest.raises(HTTPException) as caught:
        figures.figure_image(DOC_ID)
    assert caught.value.status_code == 404

    file_storage.save_bytes(f"figures/{name}", b"png")
    response = figures.figure_image(DOC_ID)
    assert (response.body, response.media_type) == (b"png", "image/png")

    bucket.offline = True
    with pytest.raises(HTTPException) as caught:
        figures.figure_image(DOC_ID)
    assert caught.value.status_code == 503


def test_copy_script_checks_skips_and_never_overwrites(bucket, folders):
    from scripts.copy_files_to_r2 import copy_file

    storage = file_storage.R2Storage(bucket, "test")
    path = folders / "a.pdf"
    path.write_bytes(PDF)
    assert copy_file(storage, "papers/a.pdf", path) == "copied"
    assert copy_file(storage, "papers/a.pdf", path) == "skipped"
    path.write_bytes(b"%PDF-1.7 other")
    with pytest.raises(RuntimeError, match="different file"):
        copy_file(storage, "papers/a.pdf", path)
    assert bucket.files["papers/a.pdf"][0] == PDF
    assert path.exists()


def test_copy_script_tries_again_when_the_connection_drops(monkeypatch):
    from scripts import copy_files_to_r2 as script

    results = [file_storage.StorageError("dropped"), "copied"]

    def copy_file(*_):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(script.time, "sleep", lambda _: None)
    monkeypatch.setattr(script, "copy_file", copy_file)
    assert script.copy_with_retries(None, "papers/a.pdf", None) == "copied"

    results.extend([file_storage.StorageError("dropped")] * script.ATTEMPTS)
    with pytest.raises(file_storage.StorageError):
        script.copy_with_retries(None, "papers/a.pdf", None)
