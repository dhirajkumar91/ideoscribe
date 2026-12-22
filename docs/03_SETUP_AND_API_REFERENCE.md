# 3. Environment Setup & API Reference

---

## A. Environment Configuration (`backend/.env`)

Environment configuration is read via standard `python-dotenv` (`load_dotenv`) and centralized in [`backend/research_core/config.py`](file:///x:/projects/research_project/topicdoc-finder/backend/research_core/config.py) via `PlatformSettings.from_env(load_backend_dotenv=True)` and `get_settings()`:

- **Backend `.env` Resolution**: `PlatformSettings.from_env(load_backend_dotenv=True)` resolves `backend/.env` relative to `research_core/config.py` using `load_dotenv(..., override=False)`.
- **Explicit Precedence**: Real OS/deployment environment variables always take precedence over `.env` values (`override=False`).
- **Settings Reload**: Call `get_settings(reload=True)` or restart `uvicorn` after editing `backend/.env`.

### Key Environment Variables (`backend/.env.example`)

| Group | Variables | Notes |
|---|---|---|
| **Groq** | `GROQ_API_KEY`, `GROQ_FAST_MODEL=qwen/qwen3.8-27b`, `GROQ_REASONING_MODEL=openai/gpt-oss-120b`, `GROQ_MAX_CONCURRENT_REQUESTS=2` | Primary fast supervisor & reasoning provider |
| **SambaNova** | `SAMBANOVA_API_KEY`, `SAMBANOVA_BASE_URL=https://api.sambanova.ai/v1`, `SAMBANOVA_REASONING_MODEL=gpt-oss-120b` | Secondary reasoning & reviewer provider |
| **OpenRouter** | `OPENROUTER_API_KEY`, `OPENROUTER_FAST_MODEL`, `OPENROUTER_REASONING_MODEL` | Emergency fallback; model IDs must end in `:free` under `LLM_FREE_TIER_ONLY=true` |
| **Gemini** | `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.8-flash`, `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite` | Embeddings, existing tools, and explicit free backup |
| **Web Search** | `EXA_API_KEY`, `BRAVE_SEARCH_API_KEY`, `TAVILY_API_KEY`, `JINA_API_KEY` *(optional)* | Exa + Brave parallel, Tavily conditional fallback, Jina page extraction |
| **Free-Tier Safety** | `LLM_FREE_TIER_ONLY=true`, `LLM_ALLOW_PAID_REQUESTS=false`, `LLM_MAX_PROVIDER_FALLBACKS=3`, `LLM_PROVIDER_COOLDOWN_SECONDS=300` | Prevents silent billing upgrades |
| **Batch & Budgets** | `MAX_PARALLEL_PAPERS=2`, `LLM_MAX_TASK_TOKEN_BUDGET=100000`, `AGENT_MAX_ITERATIONS=12` | Bounds parallel PDF and graph work |
| **Optional Redis** | `REDIS_URL=redis://localhost:6379/0` | Degrades cleanly to in-process locks if Redis is offline |

### Database Migration

Run from `backend/`:
```powershell
python -m alembic heads
python -m alembic upgrade head
```
Current migration head: `f4b8c1d29a40 (head)` (revising `e2a4c7b91f30`).

> **Security Reminder**: `DEV_AUTH_BYPASS` is active only for local workstation development (`backend/main.py`, `backend/.env`, `frontend/src/App.jsx`). Restore strict `get_current_user` / `require_admin` checks and remove `DEV_AUTH_BYPASS` before production or staging deployment.

---

## B. REST & SSE API Reference

All orchestration endpoints (`backend/api/routes/orchestration.py`) and research chat endpoints (`backend/api/routes/research_workspace.py`) run under `/api/v1` with owner isolation (`required_client_id`) and secret redaction (`redact_secrets`).

### 1. Unified Research Chat (SSE Stream)
`POST /api/v1/research/conversations/{conversation_id}/chat`

Streams standard SSE events (`message_start`, `agent_status`, `tool_start`, `tool_result`, `citation`, `message_delta`, `message_complete`, `error`) while embedding safe routing metadata:
```json
{
  "execution_id": "...",
  "message_id": "...",
  "status": "completed",
  "route": "research",
  "correlation_id": "...",
  "task_id": "...",
  "selected_supervisor": "development_supervisor",
  "selected_specialist": "development_planner",
  "selected_provider": "groq",
  "selected_model": "openai/gpt-oss-120b",
  "routing_reason": "keyword_rule:architecture_design; groq_reasoning_backup",
  "fallback_attempts": 1,
  "provider_latency_ms": 3244.16,
  "token_usage": { "input_tokens": 113, "output_tokens": 1524, "total_tokens": 1637 }
}
```

### 2. Provider, Health, Model & Role Diagnostics
| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/v1/agents/providers` | Reports `configured` vs `runtime_available` per provider + Exa/Brave status (zero keys returned) |
| `GET` | `/api/v1/agents/providers/health` | Gateway health averages, Gemini circuit breaker snapshot, quota cooldowns |
| `GET` | `/api/v1/agents/providers/usage` | Observed `x-ratelimit-*` headers, estimated RPM/TPM counters, recent call history |
| `GET` | `/api/v1/agents/models` | Capability matrix (`supports_streaming`, `supports_structured_output`, `supports_parallel_tool_calls`, `free_tier_eligible`) |
| `GET` | `/api/v1/agents/roles` | Active primary & fallback bindings per specialist role |

### 3. Hierarchical Agent Tasks
| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/agents/tasks` | Run synchronous or background (`background=true`) task with optional `idempotency_key` |
| `GET` | `/api/v1/agents/tasks/{task_id}` | Fetch task status, `selected_supervisor`, `selected_agents`, and `final_result` |
| `POST` | `/api/v1/agents/tasks/{task_id}/cancel` | Marks `cancel_requested=true` and cancels `queued`/`running` tasks |
| `GET` | `/api/v1/agents/tasks/{task_id}/events?after_seq=0&stream=false` | JSON event log or SSE replay (`stream=true`) |

### 4. Multi-Paper Batches (1–20 Papers)
| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/paper-batches` | Submit `1..20` papers with `max_concurrency` (`1..6`) and cache-first deduplication |
| `GET` | `/api/v1/paper-batches/{batch_id}` | View batch summary counts and per-paper item statuses |
| `POST` | `/api/v1/paper-batches/{batch_id}/cancel` | Cancel remaining queued papers while keeping already persisted analyses |

### 5. Immutable Research Context Packages
| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/research-context/packages` | Create immutable `v1` SHA-256 package (validates `analysis_report_refs` exist in DB) |
| `GET` | `/api/v1/research-context/packages/{package_id}?version=1` | Fetch package and verify SHA-256 integrity for the requested version |
| `GET` | `/api/v1/research-context/packages/{package_id}/versions` | List all immutable versions and digests |
| `POST` | `/api/v1/research-context/packages/{package_id}/refresh` | Create `v+1` without mutating or overwriting earlier versions |

### HTTP Error Mapping

| Status | Meaning |
|---|---|
| `403` | Cross-user ownership violation |
| `404` | Missing task, batch, context package, conversation, or referenced `AnalysisReport` |
| `422` | Schema validation failure, batch size `> 20`, or SHA-256 digest mismatch |
| `429` | Upstream rate limit or quota exhausted |
| `503` | Unconfigured provider or upstream service unavailable |
| `504` | Upstream provider timeout |
