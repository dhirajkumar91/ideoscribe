# 2. Search, Paper Batch & Context Handoff Workflows

This guide explains how Ideoscribe runs **multi-engine web research**, **20-paper batch analysis**, and **immutable Research-to-Development context handoffs**.

---

## A. Parallel Research Search Pipeline

Located in `backend/research_core/services/search_orchestrator/`.

Instead of relying on a single search engine or letting an LLM guess URLs, Ideoscribe queries independent engines in parallel, deduplicates strictly by URL/DOI/content hash, and scores coverage with deterministic rules (**0 extra LLM calls**).

```mermaid
flowchart TD
    Query["Research Query + Mode (quick | standard | deep_research)"] --> Dispatch{"Parallel Dispatch"}
    Dispatch -->|"Semantic Web"| Exa["ExaSearchAdapter"]
    Dispatch -->|"Independent Web Index"| Brave["BraveSearchAdapter"]
    Dispatch -->|"Scholarly Databases"| Acad["AcademicSearchOrchestrator (arXiv, CORE, Crossref, OpenAlex, PubMed, S2)"]

    Exa --> Merge["Normalize Canonical URLs & DOIs"]
    Brave --> Merge
    Acad --> Merge

    Merge --> Dedup["deduplicate_results() (Merge by URL / DOI / Hash Only)"]
    Dedup --> Coverage{"assess_coverage() Adequate? (>= 5 Unique Sources & Domain Diversity)"}
    Coverage -->|"No (or Primary Error)"| Tavily["Conditional Tavily Fallback (WebSearchService)"]
    Tavily --> Merge
    Coverage -->|"Yes"| JinaCheck{"Need Full Page Content?"}
    JinaCheck -->|"Sparse Top Results"| Jina["Selective JinaReaderClient (r.jina.ai)"]
    JinaCheck -->|"Snippets Enough"| Clean
    Jina --> Clean["sanitize_external_text() (Strip Prompt Injections)"]
    Clean --> Ledger["Grounded EvidenceCitation Ledger (No Unverified URLs)"]
```

### Search Modes at a Glance

| Mode | Engines Used | Academic Search | Full Page Fetch (`Jina`) | Best For |
|---|---|---|---|---|
| `quick` | Exa (or Brave fallback) | Off | Off | Fast sanity checks |
| `standard` *(default)* | Exa + Brave parallel | On | Top sparse pages only | Literature & gap verification |
| `deep_research` | Exa + Brave expanded | On | Enabled for deep review | Thorough contradiction & novelty checks |

---

## B. 20-Paper Batch Processing & Hierarchical Synthesis

Located in `backend/research_core/services/paper_batch/` and `backend/research_core/services/hierarchical_synthesis.py`.

### Why Not Put 20 PDFs Into One Giant Prompt?

| Approach | Context Overflow Risk | Citation Provenance | Free-Tier TPM Safety | Cost on Repeated Runs |
|---|---|---|---|---|
| Single giant prompt (20 PDFs) | High ("lost in the middle") | Poor (page drift) | Frequently hits `413` / `429` | Re-analyzes every paper |
| **Ideoscribe Hierarchical Batch** | **Bounded per paper & group** | **Exact page numbers + `AnalysisReport` UUIDs** | **Bounded concurrency (`MAX_PARALLEL_PAPERS=2`)** | **Cache-first (`0` calls for cached or duplicate SHA-256)** |

### Step-by-Step Pipeline

```mermaid
flowchart TD
    In["Upload / Submit 1 to 20 Papers"] --> Cache["Phase 1: Cache Lookup on AnalysisReport (SHA-256 + prompt_version)"]
    Cache -->|"Already Analyzed"| Hit["Mark 'cached' (0 LLM Calls)"]
    Cache -->|"Missing"| GroupHash["Phase 2: Group Identical Uncached File Hashes"]
    GroupHash --> Pool["Bounded ThreadPoolExecutor (max_concurrency=2)"]
    Pool --> Extract["PyMuPDF Page Extraction + Section Chunking (Preserves Page Numbers)"]
    Extract --> Budget["ContextBudgetManager (15% Safety Margin Trim)"]
    Budget --> Analyst["paper_analyst Role (qwen/qwen3.8-27b; Escalates on Schema Error)"]
    Analyst --> Save["Persist Canonical AnalysisReport in PostgreSQL"]

    Hit --> Resolve["HierarchicalSynthesisService.resolve_paper_analyses()"]
    Save --> Resolve
    Resolve --> Cluster["Cluster by Shared Methods / Datasets (semantic_method_groups)"]
    Cluster --> GroupSyn["Stage A: Group-Level Gap & Contradiction Synthesis"]
    GroupSyn --> CrossSyn["Stage B: Final Cross-Group CrossPaperGapReport Synthesis"]
```

### Partial-Failure Honesty
- If any paper fails extraction or LLM validation, the item records `failed` or `rate_limited` and the batch ends as `partial` or `failed` (never silently marked `completed`).
- `resolve_paper_analyses(..., allow_partial=False)` rejects missing analyses loudly (`422`), while `allow_partial=True` attaches explicit `missing_analysis_ids` metadata.

---

## C. Immutable Research Context Handoff

Located in `backend/research_core/services/context_handoff/service.py`.

When a researcher moves from literature discovery into Stage 1–7 development (Hypotheses, Solution Design, Methodology, Architecture, Code, Experiments), **every claim must stay pinned to the exact paper analyses and evidence version approved at handoff time**.

```mermaid
sequenceDiagram
    participant Researcher
    participant API as "Context Handoff API"
    participant Handoff as "ResearchContextHandoffService"
    participant DB as "PostgreSQL (packages + versions)"
    participant DevSup as "Development Supervisor"

    Researcher->>API: POST /api/v1/research-context/packages
    API->>Handoff: Validate every analysis_id exists in analysis_reports
    Handoff->>DB: Create package + immutable v1 snapshot (SHA-256 digest D1)
    DB-->>Researcher: Return v1 (digest D1)

    Researcher->>API: Launch task pinned to (v1, digest D1)
    API->>DevSup: verify_and_recover(package_id, expected_version=1, expected_digest=D1)
    DevSup->>DB: Check stored checksum == D1
    DB-->>DevSup: Verified v1 context

    Note over Researcher,DB: Researcher later adds new contradicting evidence
    Researcher->>API: POST /api/v1/research-context/packages/{id}/refresh
    API->>Handoff: Append immutable v2 (digest D2); v1 stays intact
    Note over API,DB: Asking for (v1, D2) fails loudly (422) — never silently substitutes v2!
```

### PostgreSQL Schema Summary (`migrations/versions/f4b8c1d29a40`)

| Table | Purpose |
|---|---|
| `agent_tasks` | Master task status, `selected_supervisor`, `selected_agents`, budgets, `final_result` |
| `agent_task_events` | Ordered (`seq`) event timeline for SSE inspection and replay |
| `agent_provider_usage` | Per-call provider, model, role, tokens, latency, and error classification |
| `paper_analysis_batches` | Batch counters (`total_papers`, `cached_count`, `completed_count`, `failed_count`) |
| `paper_analysis_batch_items` | Individual file progress & canonical `analysis_report_id` link |
| `research_context_packages` | Workspace pointer (`current_version_number`, `latest_digest`) |
| `research_context_package_versions` | Append-only JSON snapshots protected by SHA-256 `content_checksum` |
