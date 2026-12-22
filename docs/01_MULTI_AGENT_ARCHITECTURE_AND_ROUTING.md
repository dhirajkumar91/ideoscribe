# 1. Multi-Agent Architecture & Model Routing

Ideoscribe uses a **provider-neutral, hierarchical multi-agent system** built with **FastAPI**, **PostgreSQL**, and **LangGraph**. Instead of sending every message straight to a single hard-coded model, requests pass through a fast intent router and a **Master Supervisor** that picks the right specialist, right model, and safest free-tier fallback chain.

---

## Quick Mental Model (Plain English)

Think of the system like a research lab with three tiers:

1. **Front Desk (`ChatIntentRouter`)**:
   - Casual greetings (`"Hello!"`, `"Thanks"`) are answered **instantly** with zero LLM cost.
   - Simple conceptual questions (`"What is a CNN?"`) stream directly via the fast chat role (**Groq `qwen/qwen3.8-27b`** primary).
   - Research, paper-batch, web-search, and model-development requests go to the **Master Supervisor**.
2. **Master Supervisor (`MasterSupervisor` / `ResearchChatOrchestrator`)**:
   - Reads your question and authorized project context (conversation history, scoped papers, active research gap, development stage).
   - Decides deterministically (`route_master_intent`) whether this belongs to **Research** (`research_supervisor`), **Development** (`development_supervisor`), or **Both** (`hybrid`).
3. **Domain Supervisors & Specialists (`RoleBasedModelRouter`)**:
   - Picks the right provider & model for that specific specialist role using `ProviderRegistry` and free-tier rules (`LLM_FREE_TIER_ONLY=true`).
   - If a provider hits a rate limit (`429` / `413` TPM), billing/quota limit (`402`), or temporary server error (`503`), it automatically falls back to the next free-tier backup before any tokens stream to the user.

---

## End-to-End Request & Supervisor Workflow

```mermaid
flowchart TD
    User["Research Workspace UI (/api/v1/research/conversations/{id}/chat)"] --> Auth["Auth & Ownership Check (required_client_id)"]
    Auth --> PreRouter{"ChatIntentRouter (Fast Pre-Router)"}

    PreRouter -->|"Greeting / Ack"| Instant["Level 0: Instant Responder (0 LLM Calls)"]
    PreRouter -->|"Simple Conceptual Question"| Direct["Level 1: DirectChatService (Role: master_supervisor)"]
    PreRouter -->|"Sandbox Job Action"| Exec["Level 2: ChatExecutionDispatcher"]
    PreRouter -->|"Research / Development Prompt"| Master["Master Supervisor (route_master_intent)"]

    Master -->|"Research Intent"| ResSup["Research Supervisor"]
    Master -->|"Development Intent"| DevSup["Development Supervisor"]
    Master -->|"Gap + Development Handoff"| Hybrid["Research Supervisor -> Verified Handoff -> Development Supervisor"]

    subgraph ResearchTeam["Research Specialists"]
        PA["paper_analyst"]
        GR["gap_researcher"]
        CP["cross_paper_analyst"]
        WR["web_researcher (Exa + Brave + Tavily + Jina)"]
        REV["independent_reviewer"]
    end

    subgraph DevTeam["Development Specialists (Approval-Gated)"]
        DP["development_planner"]
        ARCH["architecture_agent"]
        CODE["coding_agent"]
        EXP["experiment_agent"]
    end

    ResSup --> ResearchTeam
    DevSup --> DevTeam
    Direct --> Router["RoleBasedModelRouter"]
    ResearchTeam --> Router
    DevTeam --> Router
    Router --> Stream["SSE Stream + PostgreSQL Persistence"]
```

---

## Task & Execution Lifecycle States

Every Master Supervisor task (`agent_tasks`) and telemetry stream (`agent_task_events`) follows strict deterministic states:

```mermaid
stateDiagram-v2
    [*] --> queued : Task created in agent_tasks
    queued --> running : Master Supervisor starts execution
    running --> completed : All planned steps finished cleanly
    running --> partial : Some steps succeeded and some failed
    running --> failed : Terminal error or budget limit hit
    queued --> cancelled : User clicked Cancel
    running --> cancelled : Cancel detected cleanly before final commit
```

---

## Provider & Role Routing Matrix

### Supported Providers (`research_core/providers/llm/`)

| Provider | Model(s) | Parallel Tool Calls | Free-Tier Policy | Primary Use |
|---|---|---|---|---|
| **Groq** | `qwen/qwen3.8-27b` | Yes (`true`) | Developer / free tier | Fast supervisors, direct chat, normal paper analysis |
| **Groq** | `openai/gpt-oss-120b` | No (`false`) | Developer / free tier | Complex gap synthesis, cross-paper reasoning, backup |
| **SambaNova** | `gpt-oss-120b` | No (`false`) | Account quota checked (`402` fails over cleanly) | Secondary reasoning & independent review |
| **OpenRouter** | Configured `*:free` model | Model-dependent | Strictly requires `:free` when `LLM_FREE_TIER_ONLY=true` | Emergency free fallback |
| **Gemini** | `gemini-3.8-flash`, `gemini-3.5-flash-lite` | Yes (`true`) | Preserved key pooling & circuit breaker | Embeddings, existing tools, explicit cross-provider backup |

### Default Role Assignments (`MultiAgentOrchestrationSettings`)

| Specialist / Role | Primary Choice | Fallback / Escalation | When Escalation Triggers |
|---|---|---|---|
| `master_supervisor` | Groq `qwen/qwen3.8-27b` | OpenRouter (`:free`), Groq `gpt-oss-120b`, Gemini | Pre-stream error (`429`, `413`, `503`) |
| `research_supervisor` | Groq `qwen/qwen3.8-27b` | OpenRouter (`:free`), Groq `gpt-oss-120b`, Gemini | Provider cooldown or missing key |
| `paper_analyst` | Groq `qwen/qwen3.8-27b` | Groq `openai/gpt-oss-120b` | Dense paper / JSON validation failure |
| `gap_researcher` | Groq `openai/gpt-oss-120b` | SambaNova `gpt-oss-120b`, Gemini | Cross-corpus synthesis / cooldown |
| `cross_paper_analyst` | Groq `openai/gpt-oss-120b` | SambaNova `gpt-oss-120b`, Gemini | Contradiction analysis / cooldown |
| `development_supervisor` | Groq `qwen/qwen3.8-27b` | Groq `openai/gpt-oss-120b`, SambaNova, Gemini | Prompt size (`413` ITPM) or cooldown |
| `independent_reviewer` | SambaNova `gpt-oss-120b` | Groq `qwen/qwen3.8-27b` | Claim & citation ledger checks |

---

## Automatic Failover & Error Safety Flow

```mermaid
flowchart LR
    Call["Model Call via RoleBasedModelRouter"] --> Result{"Response Status?"}
    Result -->|"200 OK"| Success["Record x-ratelimit Headers + Usage + Latency"]
    Result -->|"400 json_validate_failed / Parsing failed"| Relax["Retry Once Without Strict response_format + Parse JSON"]
    Relax -->|"Success"| Success
    Relax -->|"Still Invalid"| Fallback
    Result -->|"402 Quota / 413 TPM / 429 Rate Limit / 503 Unavailable"| Cooldown["Record Health & Cooldown State"]
    Cooldown --> Fallback{"Another Free-Tier Backup Available?"}
    Fallback -->|"Yes (Pre-Token Only)"| Next["Switch Provider (e.g. Groq -> SambaNova -> Gemini)"]
    Next --> Call
    Fallback -->|"No (or 401 Auth Failed)"| Fail["Return Classified Safe SSE Error (0 Secrets Leaked)"]
```

### Guardrails Built Into Every Turn
- **No Paid Auto-Upgrades**: `LLM_FREE_TIER_ONLY=true` and `LLM_ALLOW_PAID_REQUESTS=false` forbid silently calling paid OpenRouter models or billing-restricted fallbacks.
- **No Mid-Stream Duplication**: Fallback retries ONLY run before the first `message_delta` token is sent to the UI, and a `persisted` guard prevents duplicate assistant rows on client disconnect (`GeneratorExit`).
- **Context Size Protection**: Tool schemas and long tool observations are compacted in `graph.py:_context_prompt()` so multi-step tool calls fit within smaller free-tier TPM limits.
- **Budget Guardrails**: `BudgetLimits` caps depth (`4`), iterations (`12`), tool calls (`20`), task tokens (`100000`), and task duration (`600s`).
