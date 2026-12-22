# 4. Testing, Troubleshooting & Implementation Status

---

## A. Running Automated Tests

All standard suites run completely **offline** using mocked HTTP transports (`httpx.BaseTransport`), in-process/SQLite stores, and deterministic stubs—no live API quota is spent.

### Backend Suites (from `backend/`)
```powershell
python -m pytest tests/test_research_chat_master_orchestration.py tests/test_env_loading_and_provider_config.py tests/test_multi_agent_orchestration.py tests/test_fast_chat_routing.py tests/test_research_workspace_api.py tests/test_gemini_schema_and_reliability.py tests/test_candidate_copilot_and_revisions.py -q
```

### Frontend Suite (from `frontend/`)
```powershell
npm.cmd test
```

### Testing Conventions
- **HTTP Mocking**: Inject `httpx.Client(transport=_MockTransport(...))` into `GroqProvider`, `SambaNovaProvider`, `OpenRouterProvider`, `ExaSearchAdapter`, `BraveSearchAdapter`, and `JinaReaderClient`.
- **SQLite Concurrency**: Multi-threaded `PaperBatchService` tests must use a temporary file-backed SQLite DB with `NullPool` and `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=15000;` rather than shared `:memory:` `StaticPool`.

---

## B. Troubleshooting Playbook

| Symptom / Error | Root Cause | Solution |
|---|---|---|
| Providers show `configured=false` after editing `.env` | Server ran before keys were saved in `.env` or cached old env values | Restart `uvicorn` after saving `backend/.env` (or call `get_settings(reload=True)` / `get_provider_registry(reset=True)`). Never commit real keys to `.env.example`. |
| `400 json_validate_failed` / `Parsing failed` on Groq | Strict server JSON mode conflicted with reasoning tokens | Classified as `malformed_structured_output`; `OpenAICompatibleProvider.generate()` retries cleanly once without `response_format` and extracts JSON via `parse_json_response()`. |
| `413 Request too large ... tokens per minute (ITPM)` on Groq | Verbose tool schemas/observations exceeded free-tier minute TPM | Tool schemas & observations are compacted in `graph.py:_context_prompt()`, and HTTP `413` classifies as `rate_limited` so `RoleBasedModelRouter` immediately falls back to larger models. |
| `402 PAYMENT_METHOD_REQUIRED` (`balance_units: 0`) | Account credit exhausted on provider (e.g., SambaNova) | Classified as `quota_exhausted`; triggers cooldown and automatically fails over to remaining free-tier backups (e.g., Gemini). |
| `422` on `/agents/tasks` with `context_package_id` | Supplied `version` or `context_snapshot_digest` does not match stored snapshot | Inspect `/versions` and pass exact matching `(version, snapshot_digest)`. Older pinned versions are never silently overwritten. |
| `404` on `/research-context/packages` | Referenced `analysis_report_refs[].analysis_id` missing from PostgreSQL | Run paper batch or single-paper analysis first so canonical `AnalysisReport` exists. |
| `503` Provider unconfigured | Missing API key or OpenRouter model missing `:free` suffix | Add valid credentials in `backend/.env` and verify via `GET /api/v1/agents/providers`. |

---

## C. Truthful Implementation & Verification Status

| Component | State | Verification Evidence |
|---|---|---|
| **Centralized `.env` Loader & `ProviderRegistry`** | Implemented & Verified | [`test_env_loading_and_provider_config.py`](file:///x:/projects/research_project/topicdoc-finder/backend/tests/test_env_loading_and_provider_config.py) + live `GET /api/v1/agents/providers` (`groq`, `sambanova`, `openrouter`, `gemini`, `exa` detected; `brave` unconfigured as expected). |
| **Master Supervisor Chat Integration (`stream_chat` + `ResearchChatOrchestrator`)** | Implemented & Verified | [`test_research_chat_master_orchestration.py`](file:///x:/projects/research_project/topicdoc-finder/backend/tests/test_research_chat_master_orchestration.py) + live `POST /api/v1/research/conversations/{id}/chat` SSE persistence & Chrome E2E verification. |
| **Multi-Provider LLM Gateway & Fallback (`Groq`, `SambaNova`, `OpenRouter`, `Gemini`)** | Implemented & Verified | Live Groq `qwen/qwen3.8-27b` & `openai/gpt-oss-120b` completed real streamed/structured turns; SambaNova `402` and Groq `413` tested live failover cleanly to Gemini (`gemini-3.8-flash`). |
| **Parallel Search (`Exa` + `Brave` + `Tavily` + `Jina`)** | Implemented & Unit Tested | Mocked HTTP & fallback tests passed; `EXA_API_KEY` and `TAVILY_API_KEY` active locally; `BRAVE_SEARCH_API_KEY` not configured locally. |
| **20-Paper Batch & Hierarchical Synthesis** | Implemented & Integration Tested | Real PyMuPDF PDFs + cache hit reuse + identical SHA-256 dedup (`17` calls across `20` papers) + `CrossPaperGapReport` persistence verified. |
| **Immutable Context Packages (`ResearchContextHandoffService`)** | Implemented & Verified | `v1` -> `v2` refresh, SHA-256 mismatch `422`, and PostgreSQL Alembic migration `f4b8c1d29a40 (head)` verified. |
| **Frontend Routing Badge & Research Workspace** | Implemented & Browser Verified | `npm.cmd test` (**46 passed, 0 failed**) + live Chrome verification of `master_supervisor / groq · qwen/qwen3.8-27b`, `groq · openai/gpt-oss-120b`, `development_supervisor / development_planner / gemini · gemini-3.8-flash`, and reload persistence. |

### Latest Automated Run Snapshot
- **Backend pytest (`7` orchestration, env, chat, schema & copilot suites)**: **53 passed, 1 skipped, 0 failed** (`test_live_gemini_compact_agent_decision_schema_integration` skipped unless `GEMINI_LIVE_INTEGRATION_TEST=1`).
- **Frontend tests (`node --test`)**: **46 passed, 0 failed**.
