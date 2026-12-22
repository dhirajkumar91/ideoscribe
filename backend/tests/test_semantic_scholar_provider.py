import pytest
import requests

from discovery.sources import semantic_scholar


class _FakeResponse:
    def __init__(self, status_code=200, data=None, headers=None):
        self.status_code = status_code
        self._data = data or {"data": []}
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")

    def json(self):
        return self._data


def _paper_data():
    return {
        "data": [
            {
                "title": "Multilingual dysarthria detection",
                "abstract": "Severity detection for dysarthria speech.",
                "authors": [{"name": "Alice Smith"}],
                "year": 2024,
                "externalIds": {"DOI": "10.1234/s2paper"},
                "url": "https://www.semanticscholar.org/paper/abc123",
                "openAccessPdf": {"url": "https://example.org/paper.pdf"},
                "publicationDate": "2024-01-15",
            }
        ]
    }


@pytest.fixture
def _fast_retries(monkeypatch):
    """Disable pacing and make backoff instant/deterministic in tests."""
    monkeypatch.setenv("SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_BASE_BACKOFF_SECONDS", "0.01")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_MAX_BACKOFF_SECONDS", "0.05")
    monkeypatch.setenv("SEMANTIC_SCHOLAR_MAX_RETRIES", "2")
    monkeypatch.setattr(semantic_scholar.random, "uniform", lambda a, b: 0.0)
    semantic_scholar._last_request_at = None
    yield
    semantic_scholar._last_request_at = None


def _sequence_get(monkeypatch, responses, calls):
    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(
            {"url": url, "params": params, "headers": headers, "timeout": timeout}
        )
        index = min(len(calls) - 1, len(responses) - 1)
        return responses[index]

    monkeypatch.setattr(semantic_scholar.requests, "get", fake_get)


def test_sends_api_key_header_when_env_configured(monkeypatch, _fast_retries):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-api-key")
    calls = []
    _sequence_get(monkeypatch, [_FakeResponse(200, _paper_data())], calls)

    papers = semantic_scholar.search_semantic_scholar(
        "multilingual dysarthria detection", max_results=5
    )

    assert len(papers) == 1
    assert papers[0]["title"] == "Multilingual dysarthria detection"
    assert papers[0]["pdf_url"] == "https://example.org/paper.pdf"
    assert calls[0]["headers"] == {"x-api-key": "test-api-key"}
    assert calls[0]["params"]["limit"] == 5


def test_no_api_key_header_when_env_not_configured(monkeypatch, _fast_retries):
    monkeypatch.delenv("SEMANTIC_SCHOLAR_API_KEY", raising=False)
    monkeypatch.delenv("S2_API_KEY", raising=False)
    calls = []
    _sequence_get(monkeypatch, [_FakeResponse(200, _paper_data())], calls)

    papers = semantic_scholar.search_semantic_scholar("dysarthria", max_results=1)

    assert len(papers) == 1
    assert "x-api-key" not in (calls[0]["headers"] or {})


def test_retries_429_with_bounded_backoff_then_succeeds(monkeypatch, _fast_retries):
    monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "test-api-key")
    sleeps = []
    monkeypatch.setattr(semantic_scholar.time, "sleep", sleeps.append)

    calls = []
    _sequence_get(
        monkeypatch,
        [
            _FakeResponse(429),
            _FakeResponse(429),
            _FakeResponse(200, _paper_data()),
        ],
        calls,
    )

    papers = semantic_scholar.search_semantic_scholar(
        "multilingual dysarthria detection", max_results=5
    )

    assert len(papers) == 1
    assert len(calls) == 3
    assert all(call["headers"] == {"x-api-key": "test-api-key"} for call in calls)
    # Two bounded backoff sleeps, exponentially non-decreasing, capped.
    assert len(sleeps) == 2
    assert sleeps[0] <= sleeps[1]
    assert all(delay <= 0.05 for delay in sleeps)


def test_exhausted_429_retries_raise_clean_error(monkeypatch, _fast_retries):
    sleeps = []
    monkeypatch.setattr(semantic_scholar.time, "sleep", sleeps.append)
    calls = []
    _sequence_get(monkeypatch, [_FakeResponse(429)], calls)

    with pytest.raises(RuntimeError, match="429"):
        semantic_scholar.search_semantic_scholar("dysarthria", max_results=5)

    # 1 initial attempt + 2 bounded retries, then the orchestrator can
    # record this in source_errors and keep other sources' results.
    assert len(calls) == 3
    assert len(sleeps) == 2
    assert all(delay <= 0.05 for delay in sleeps)


def test_retry_after_header_is_capped(monkeypatch, _fast_retries):
    sleeps = []
    monkeypatch.setattr(semantic_scholar.time, "sleep", sleeps.append)
    calls = []
    _sequence_get(
        monkeypatch,
        [
            _FakeResponse(429, headers={"Retry-After": "60"}),
            _FakeResponse(200, _paper_data()),
        ],
        calls,
    )

    papers = semantic_scholar.search_semantic_scholar("dysarthria", max_results=5)

    assert len(papers) == 1
    assert len(calls) == 2
    # A 60s Retry-After must be capped so the admin request stays fast.
    assert sleeps == [0.05]


def test_non_429_http_error_is_not_retried(monkeypatch, _fast_retries):
    calls = []
    _sequence_get(monkeypatch, [_FakeResponse(500)], calls)

    with pytest.raises(RuntimeError, match="500"):
        semantic_scholar.search_semantic_scholar("dysarthria", max_results=5)

    assert len(calls) == 1
