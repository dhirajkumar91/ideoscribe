"""Paper downloads say why they failed, and work when the app folder is read-only."""

from __future__ import annotations

import hashlib
import io

import pytest
import requests

from discovery import downloader

PDF = b"%PDF-1.7\n" + b"x" * 2048


class _Raw:
    def __init__(self, body):
        self._stream = io.BytesIO(body)

    def read1(self, size, decode_content=True):
        return self._stream.read(min(size, 512))


class _Response:
    def __init__(self, body=b"", status=200, content_type="application/pdf", url="https://arxiv.org/pdf/1"):
        self.raw = _Raw(body)
        self.status_code = status
        self.headers = {"Content-Type": content_type}
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error", response=self)

    def close(self):
        pass


class _Session:
    def __init__(self, outcome):
        self.outcome = outcome

    def get(self, url, **kwargs):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.fixture
def respond(monkeypatch):
    def set_outcome(outcome):
        monkeypatch.setattr(downloader, "_http_session", lambda: _Session(outcome))
    return set_outcome


# ------------------------------------------------------------------ where unfinished downloads go

def test_with_r2_unfinished_downloads_go_to_the_temporary_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "r2")
    monkeypatch.setenv("DOWNLOAD_TEMP_DIR", str(tmp_path))
    path = downloader.temporary_path_for(downloader.DOWNLOAD_DIR / "My paper.pdf")
    assert path.parent == tmp_path / "ideoscribe-downloads"
    assert path.parent.is_dir()
    assert path.name.startswith("My paper.") and path.suffix == ".part"


def test_with_local_storage_they_stay_next_to_the_library(monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "local")
    path = downloader.temporary_path_for(downloader.DOWNLOAD_DIR / "My paper.pdf")
    assert path.parent == downloader.DOWNLOAD_DIR


# ------------------------------------------------------------------ reasons

def test_a_good_pdf_is_saved_and_hashed(tmp_path, respond):
    respond(_Response(PDF))
    target = tmp_path / "a.part"
    assert downloader.download_pdf_to_temp("https://arxiv.org/pdf/1", target) == hashlib.sha256(PDF).hexdigest()
    assert target.read_bytes() == PDF
    assert downloader.last_failure_reason() is None


@pytest.mark.parametrize(("outcome", "reason"), [
    (_Response(b"<html>please verify</html>" * 60, content_type="text/html"), "arxiv.org sent a web page, not a PDF"),
    (_Response(b"", content_type="application/pdf"), "arxiv.org sent an empty response"),
    (_Response(b"denied", status=403), "arxiv.org answered HTTP 403"),
    (requests.ConnectTimeout("timed out"), "arxiv.org did not respond in time"),
    (requests.ConnectionError("refused"), "could not connect to arxiv.org"),
])
def test_a_failed_url_says_why(tmp_path, respond, outcome, reason):
    respond(outcome)
    assert downloader.download_pdf_to_temp("https://arxiv.org/pdf/1", tmp_path / "a.part") is None
    assert downloader.last_failure_reason() == reason


def test_a_file_that_cannot_be_written_is_a_server_problem(tmp_path, respond):
    respond(_Response(PDF))
    with pytest.raises(downloader.SaveFailed):
        downloader.download_pdf_to_temp("https://arxiv.org/pdf/1", tmp_path / "missing-folder" / "a.part")
    assert downloader.last_failure_reason().startswith("could not save the file on the server: ")


# ------------------------------------------------------------------ the per-paper message

@pytest.fixture
def paper_download(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "r2")
    monkeypatch.setenv("DOWNLOAD_TEMP_DIR", str(tmp_path))
    monkeypatch.setattr(downloader, "find_existing_document", lambda **_: None)
    tried = []
    monkeypatch.setattr(downloader, "find_alternative_pdf_urls", lambda paper: tried.append("alternatives") or [
        "https://core.ac.uk/download/1.pdf",
    ])
    return tried


def test_the_message_lists_why_each_url_failed(paper_download, monkeypatch):
    outcomes = {
        "https://arxiv.org/pdf/1": _Response(b"<html>" * 400, content_type="text/html"),
        "https://core.ac.uk/download/1.pdf": _Response(b"no", status=404, url="https://core.ac.uk/download/1.pdf"),
    }

    class Session:
        def get(self, url, **kwargs):
            return outcomes[url]

    monkeypatch.setattr(downloader, "_http_session", lambda: Session())
    result = downloader.download_and_register_paper({"title": "T", "pdf_url": "https://arxiv.org/pdf/1"})
    assert result["status"] == "failed"
    assert result["message"] == (
        "Original PDF unavailable. All discovered alternative URLs failed or returned invalid PDFs: "
        "arxiv.org sent a web page, not a PDF; core.ac.uk answered HTTP 404."
    )


def test_a_save_failure_stops_at_once_and_says_so(paper_download, monkeypatch):
    def unwritable(url, path):
        downloader._set_failure("could not save the file on the server: Read-only file system")
        raise downloader.SaveFailed(OSError(30, "Read-only file system"))

    monkeypatch.setattr(downloader, "download_pdf_to_temp", unwritable)
    result = downloader.download_and_register_paper({"title": "T", "pdf_url": "https://arxiv.org/pdf/1"})
    assert result == {
        "status": "failed",
        "title": "T",
        "message": "The PDF was downloaded but could not save the file on the server: Read-only file system.",
    }
    assert paper_download == []  # no alternatives tried: they would fail the same way
