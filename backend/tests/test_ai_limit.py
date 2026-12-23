"""Daily AI limit per person: who is counted, who is stopped, and when."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import auth.ai_limit as ai_limit
import auth.dependencies as deps
import usage_tracking
from api.client_identity import optional_client_id
from auth.ai_limit import check_daily_ai_limit
from usage_tracking import UsageActionMiddleware, record_usage

USER = {"id": "00000000-0000-0000-0000-00000000000b", "role": "user"}
OTHER = {"id": "00000000-0000-0000-0000-00000000000c", "role": "user"}
ADMIN = {"id": "00000000-0000-0000-0000-00000000000a", "role": "admin"}
TOKENS = {"user": USER, "other": OTHER, "admin": ADMIN}


@pytest.fixture
def rows(monkeypatch):
    """Usage kept in a list instead of the database."""
    saved = []
    monkeypatch.setenv("AI_USAGE_TRACKING", "on")
    monkeypatch.setenv("AI_DAILY_TOKENS_PER_USER", "100")
    monkeypatch.setenv("AI_DAILY_TOKENS_PER_GUEST", "50")
    monkeypatch.setenv("DEV_AUTH_BYPASS", "false")
    monkeypatch.setenv("TOPICDOC_DEV_AUTH_BYPASS", "false")
    monkeypatch.setattr(usage_tracking, "_paused_until", 0.0)
    monkeypatch.setattr(usage_tracking, "_save", saved.append)
    monkeypatch.setattr(deps, "user_for_token", TOKENS.get)
    monkeypatch.setattr(
        ai_limit, "_tokens_used",
        lambda used_by, since: sum(r["total_tokens"] for r in saved if r["used_by"] == used_by),
    )
    return saved


@pytest.fixture
def ask(rows):
    app = FastAPI()
    app.add_middleware(UsageActionMiddleware)

    @app.post("/ai")
    def ai(client_id: str | None = Depends(optional_client_id)):
        check_daily_ai_limit()
        record_usage(provider="p", model="m", step="s", input_tokens=60)

    def send(token=None, ip="10.0.0.1"):
        client = TestClient(app, client=(ip, 5000))
        return client.post("/ai", headers={"Authorization": f"Bearer {token}"} if token else {})

    return send


def test_user_is_stopped_at_the_limit_and_others_are_not(ask, rows):
    assert [ask("user").status_code for _ in range(3)] == [200, 200, 429]
    assert {row["used_by"] for row in rows} == {USER["id"]}
    assert ask("other").status_code == 200


def test_message_and_wait_time(ask):
    ask("user"), ask("user")
    response = ask("user")
    assert "midnight (India time)" in response.json()["detail"]
    assert 0 < int(response.headers["Retry-After"]) <= 24 * 60 * 60 + 1


def test_guests_are_limited_per_address_without_saving_it(ask, rows):
    assert [ask().status_code for _ in range(2)] == [200, 429]
    assert "Sign in" in ask().json()["detail"]
    assert ask(ip="10.0.0.2").status_code == 200
    assert all(r["used_by"].startswith("guest:") and "10.0.0" not in r["used_by"] for r in rows)
    assert ask("user").status_code == 200  # signing in gives the user's own allowance


def test_admins_and_zero_are_not_limited(ask, monkeypatch):
    assert [ask("admin").status_code for _ in range(4)] == [200] * 4
    monkeypatch.setenv("AI_DAILY_TOKENS_PER_USER", "0")
    assert [ask("user").status_code for _ in range(4)] == [200] * 4


def test_database_problem_lets_the_request_through(ask, monkeypatch):
    def broken(*_):
        raise ConnectionError
    monkeypatch.setattr(ai_limit, "_tokens_used", broken)
    assert ask("user").status_code == 200


def test_nobody_is_limited_outside_a_request(rows):
    check_daily_ai_limit()
    record_usage(provider="p", model="m", step="s", input_tokens=1)
    assert rows[0]["used_by"] is None


@pytest.fixture
def real_app(rows, monkeypatch):
    from main import app
    monkeypatch.setattr(ai_limit, "_tokens_used", lambda *_: 10**9)
    return TestClient(app)


PDF = ("paper.pdf", b"%PDF-1.4", "application/pdf")


COPILOT = "/api/v1/research/development-workspaces/w/candidates/hypothesis/a/copilot"


@pytest.mark.parametrize("path, body", [
    ("/api/search/summary/", {"json": {"query": "limit test", "document_id": "00000000-0000-0000-0000-000000000009"}}),
    ("/api/search/", {"json": {"query": "limit test question", "include_summaries": True}}),
    ("/api/v1/quick-tools/paper-analysis", {"files": {"file": PDF}}),
    ("/api/v1/quick-tools/research-gap", {"files": {"files": PDF}}),
    ("/api/v1/quick-tools/cross-paper-analysis", {"files": {"files": PDF}}),
    ("/api/v1/research/conversations/x/chat", {"json": {"message": "hello"}}),
    ("/api/v1/research/gaps/x/verify", {"json": {}}),
    (f"{COPILOT}/chat", {"json": {"message": "hello"}}),
    (f"{COPILOT}/revisions", {"json": {"instruction": "make it shorter"}}),
    ("/api/solution-designs/x/model-designs/generate", {"json": {}}),
    ("/api/code-projects/x/repair-proposal", {}),
])
def test_ai_features_refuse_before_doing_any_work(real_app, path, body):
    response = real_app.post(path, headers={"Authorization": "Bearer user"}, **body)
    assert response.status_code == 429, response.text
    assert "AI allowance" in response.json()["detail"]


def test_plain_search_still_works_at_the_limit(real_app, monkeypatch):
    from api.routes import search
    monkeypatch.setattr(search, "get_cached_search_result", lambda *_, **__: None)
    monkeypatch.setattr(search, "cache_search_result", lambda *_, **__: None)
    monkeypatch.setattr(search, "create_search_session", lambda **_: ("s", "e"))
    monkeypatch.setattr(search, "search_research_papers",
                        lambda **_: {"results": [], "relevant_tables": [], "relevant_figures": []})
    monkeypatch.setattr(search, "generate_session_title", lambda *_: pytest.fail("used AI for a title"))
    response = real_app.post("/api/search/", headers={"Authorization": "Bearer user"},
                             json={"query": "limit test", "include_summaries": False})
    assert response.status_code == 200
