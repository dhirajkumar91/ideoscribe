# Ideoscribe

**An AI research assistant that answers questions from your own library of academic papers.**

Ask a research question in plain language. Ideoscribe searches an indexed collection of full-text papers, ranks the most relevant documents, and shows the exact passages, tables and figures that support each answer, with a per-paper summary written for the question you asked.

Chats are saved, so you can come back to your research, search your previous chats, and share a read-only link. Ideoscribe also includes tools for analyzing your own PDFs: single-paper analysis, research-gap analysis and cross-paper comparison.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Building the paper library](#building-the-paper-library)
- [Configuration](#configuration)
- [Accounts and roles](#accounts-and-roles)
- [API overview](#api-overview)
- [Testing and evaluation](#testing-and-evaluation)
- [Troubleshooting](#troubleshooting)

---

## Features

### Research chat
- **Ask in plain language:** questions run against the indexed library, not the open web, so every answer is traceable to a paper.
- **Ranked documents with evidence:** each result shows the matching passages with page numbers, a relevance bar, and the paper's relevant tables and figures.
- **Question-aware summaries:** each paper gets a summary focused on your question, with key findings. Summaries stream in after the results appear.
- **Follow-up questions:** up to 10 questions per chat. Filter and sort each answer by source or date.
- **Voice input:** dictate a question. Audio is transcribed by Whisper on Groq, and the browser's own speech recognition is used as a fallback. Audio is never stored.

### Your research
- **Recents:** saved chats in the sidebar, which you can rename, pin and delete.
- **Search chats:** find any previous chat by its title or by a question asked in it (sidebar, or <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd>).
- **Share:** create a public, read-only link to a snapshot of a chat.
- **Projects:** group research into workspaces.

### Analysis tools (signed-in users)
- **Paper Analysis:** upload a PDF and get a structured analysis.
- **Paper Gap Analyzer:** find open research gaps in a paper.
- **Cross Paper Analysis:** compare several uploaded papers.

### Library management (admins)
- **Discovery:** search six scholarly sources at once: arXiv, CORE, Crossref, OpenAlex, PubMed and Semantic Scholar. Results are deduplicated and ranked.
- **Downloads and processing:** fetch open-access PDFs and run the processing pipeline, with status tracking and recovery of stuck jobs.
- **Users:** manage accounts and roles.

### Experience
- Light and dark themes, a resizable or collapsible sidebar, and a mobile layout.
- Guests can search without an account. Guest searches are limited to 20 per hour and aren't saved.

---

## How it works

```mermaid
flowchart LR
    subgraph Ingestion["Library ingestion (admin)"]
        A[Discover papers<br/>6 scholarly APIs] --> B[Download PDFs]
        B --> C[Extract text, pages,<br/>tables and figures]
        C --> D[Chunk by section]
        D --> E[Embed with Gemini]
        E --> F[(PostgreSQL<br/>+ pgvector)]
    end

    subgraph Query["Answering a question"]
        Q[Question] --> H[Hybrid retrieval<br/>vector + full-text]
        F --> H
        H --> R[Cross-encoder<br/>reranking]
        R --> G[Relevance gating<br/>and diversification]
        G --> S[Results: passages,<br/>tables, figures]
        S --> M[Question-aware summaries<br/>Groq → Gemini → extractive]
    end
```

Both pipelines are [LangGraph](https://langchain-ai.github.io/langgraph/) state graphs built on [LangChain](https://python.langchain.com/) components: Gemini embeddings are a LangChain `Embeddings` model, and the pgvector, full-text and hybrid searches are LangChain retrievers.

| Pipeline | Graph | Entry point |
|---|---|---|
| Ingestion (one PDF) | `claim → extract_pdf → build_sections → chunk_sections → embed_chunks → embed_tables → extract_figures → persist → mark_completed` | `ingestion/pipeline.py` · `process_document()` |
| Candidate retrieval | `embed_query →` 6 parallel searches (semantic/lexical × chunks/tables/figures) `→ fuse` | `retrieval/candidates.py` · `search_document_content()` |
| Query | `retrieve → rerank → diversify → assemble_documents → finalize` | `retrieval/pipeline.py` · `search_research_papers()` |

1. **Ingestion.** Each PDF is parsed with PyMuPDF into pages, section-aware text chunks, tables and figures. Chunks, tables and figures are embedded with Gemini embeddings (768 dimensions) and stored in PostgreSQL with pgvector HNSW indexes and a full-text index.
2. **Retrieval.** A question is matched with hybrid search, combining vector similarity and keyword full-text search. Candidate passages and documents are then reranked by a local cross-encoder (`cross-encoder/ms-marco-MiniLM-L6-v2`, running on the CPU).
3. **Gating.** Relevance thresholds drop weak matches. Results are diversified across documents, and the best passages, tables and figures are kept for each paper.
4. **Summaries.** Summaries are generated per paper and focused on the question. Groq is the primary provider and Gemini the secondary, with OpenAI as an optional last backup; if none is available, an extractive summary is used, so a result always has a summary.

API keys are pooled: every `GEMINI_API_KEY*` and `GROQ_API_KEY*` in `.env` joins a pool that rotates keys and pauses rate-limited ones (see `backend/key_pool.py`).

Research chat picks its models with a role-based router: Groq first, then other configured providers, then Gemini (see `docs/01_MULTI_AGENT_ARCHITECTURE_AND_ROUTING.md`). The gap tools use Gemini, then Groq, then OpenAI (see `backend/chat_backup.py`).

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19, React Router 7, Vite 8, Tailwind CSS 4, lucide-react |
| Backend | Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2, Alembic |
| Database | PostgreSQL with the [pgvector](https://github.com/pgvector/pgvector) extension |
| PDF processing | PyMuPDF / pymupdf4llm |
| Embeddings | Google Gemini (`gemini-embedding-2`) |
| Reranking | Cross-encoder in ONNX format (runs locally with onnxruntime) |
| Summaries and analysis | Groq (`openai/gpt-oss-120b` / `-20b`), Google Gemini, OpenAI (`gpt-6-luna`) as backup |
| Speech-to-text | Whisper (`whisper-large-v3-turbo`) on Groq |
| Email | SMTP (verification codes and password reset) |

---

## Repository layout

```
ideoscribe/
├── backend/
│   ├── main.py                  # FastAPI app: routers, CORS, startup warm-up
│   ├── api/
│   │   ├── routes/              # HTTP endpoints (search, activity, auth, admin, tools…)
│   │   ├── schemas/             # Pydantic request/response models
│   │   └── services/            # Upload-based analysis tools
│   ├── auth/                    # Sessions, password hashing, email codes, rate limits
│   ├── database/
│   │   ├── models/              # SQLAlchemy models
│   │   └── *_repository.py      # Data access
│   ├── migrations/              # Alembic migrations
│   ├── discovery/               # FIND papers: scholarly APIs, ranking, dedup, PDF download
│   │   └── sources/             # arXiv, CORE, Crossref, OpenAlex, PubMed, Semantic Scholar
│   ├── ingestion/               # WRITE path: PDF → chunks/tables/figures + embeddings
│   │   ├── pipeline.py          # LangGraph ingestion workflow (process_document)
│   │   ├── batch.py             # Process all pending documents
│   │   ├── extraction/          # PDF text, layout, headings, tables (PyMuPDF)
│   │   ├── figures/             # Figure detection, captions, storage
│   │   ├── chunking.py          # Lines → sections → provenance-aware chunks
│   │   └── embedding.py         # Batch embedding of chunks, tables, figures
│   ├── file_storage.py          # PDFs and figures: local folders or Cloudflare R2
│   ├── embeddings/gemini.py     # LangChain Embeddings: Gemini, batched, key-pooled
│   ├── retrieval/               # READ path: question → ranked papers with evidence
│   │   ├── pipeline.py          # LangGraph query pipeline (search_research_papers)
│   │   ├── candidates.py        # LangGraph parallel hybrid retrieval
│   │   ├── retrievers.py        # LangChain retrievers: pgvector, full-text, hybrid
│   │   ├── fusion.py            # Reciprocal Rank Fusion, per-paper diversification
│   │   ├── reranker.py          # Cross-encoder reranking
│   │   └── gating.py, passages.py, evidence_filtering.py, cache.py, table_display.py
│   ├── summarization/           # Question-aware summaries, research briefs, chat titles
│   ├── speech/                  # Voice transcription
│   ├── evaluation/              # Retrieval evaluation dataset and runner
│   ├── scripts/                 # Admin and maintenance scripts
│   ├── tests/                   # pytest suite
│   └── requirements.txt
└── frontend/
    └── src/
        ├── pages/               # Search workspace, tools, admin, auth pages
        ├── layouts/             # User and admin shells (sidebar, header)
        ├── components/          # Result cards, dialogs, voice input…
        ├── hooks/               # Theme, voice input, resizable sidebar…
        ├── services/            # API clients
        └── utils/
```

---

## Getting started

### Prerequisites

- **Python 3.12**
- **Node.js 20.19+ or 22.12+** (required by Vite 8)
- **PostgreSQL 15+** with the **pgvector** extension installed
- API keys: **Google Gemini** (required, for embeddings) and **Groq** (recommended, for summaries and voice input)

### 1. Database

Create a database and a user. The migrations enable `pgvector` themselves (`CREATE EXTENSION IF NOT EXISTS vector`), but the extension must be installed on the server, and the user needs permission to create it.

```sql
CREATE DATABASE ideoscribe;
CREATE USER ideoscribe WITH PASSWORD 'change-me';
GRANT ALL PRIVILEGES ON DATABASE ideoscribe TO ideoscribe;
```

### 2. Backend

```bash
cd backend
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # then fill in the values (see Configuration)
alembic upgrade head          # create the schema
python scripts/seed_admin.py  # create the first admin account (dev/staging only, interactive prompt)
uvicorn main:app --reload --port 8000
```

The API runs at `http://localhost:8000`, and interactive docs are at `http://localhost:8000/docs`. On startup, the reranker and embedding client warm up in the background, so the first search is fast.

### 3. Frontend

```bash
cd frontend
npm install
cp .env.example .env
# set VITE_API_BASE_URL=http://localhost:8000
npm run dev
```

Open `http://localhost:5173`.

> The backend accepts browser requests only from `http://localhost:5173` and `http://127.0.0.1:5173`. If you serve the frontend from another origin, set `CORS_ORIGINS` in `backend/.env`.

### Production build

```bash
cd frontend
npm run build      # outputs to frontend/dist
npm run preview    # serves the build locally
```

### Live site (Docker)

The `deploy/` folder runs the whole site on one server: Caddy (HTTPS and the website), the API and PostgreSQL, with files in Cloudflare R2. See [deploy/README.md](deploy/README.md).

---

## Building the paper library

Search only returns papers that have been processed, so a new install starts empty. There are two ways to fill it.

**From the admin panel (`/admin`):**
1. **Discovery:** search a topic across all six sources.
2. **Download:** fetch the open-access PDFs of the papers you choose, or add one by URL.
3. **Documents / Processing:** process pending documents. You can process them one at a time or in batches, track their status, and reprocess them.

**From the command line** (run from `backend/`):

```bash
# Register PDFs already placed in backend/downloads/
python scripts/register_local_pdfs.py

# Store short file names (papers/x.pdf) for documents that still have absolute paths
python scripts/repair_file_paths.py            # shows the changes; add --apply to save

# Copy all files the database uses to Cloudflare R2 (nothing is deleted here)
python scripts/copy_files_to_r2.py             # shows the files; add --apply to copy

# Extract, chunk and embed pending documents (also recovers jobs stuck > 30 min)
python -m ingestion.batch            # add --limit N to process more than 10

# Extract figures for documents processed before figure extraction existed
python scripts/backfill_figures.py
```

### Monitoring AI token usage

Every Gemini and Groq text or embedding call is saved in the `ai_usage` table with its token counts (no prompts or content). Run from `backend/`:

```bash
python scripts/usage_report.py               # tokens per action, last 7 days
python scripts/usage_report.py --by step     # or: model, day
python scripts/usage_report.py --recent 10   # the latest single actions
```

Set `AI_USAGE_TRACKING=off` to turn recording off.

**Daily limit per person.** `AI_DAILY_TOKENS_PER_USER` and `AI_DAILY_TOKENS_PER_GUEST` (per IP address) stop summaries, chat and analysis for the rest of the day (India time) once someone has used that many tokens. Searching and saved work stay available, and admins are not limited. The default is 0 (no limit) in development and 100,000 / 30,000 on the live site. The limit counts from the recorded usage, so it needs `AI_USAGE_TRACKING=on`.

---

## Configuration

All backend settings live in `backend/.env`; start from `backend/.env.example`.

### Required

| Variable | Description |
|---|---|
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` | PostgreSQL connection |
| `GEMINI_API_KEY` | Gemini key, used for embeddings and as a summary fallback |

### AI providers

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY2`, `GEMINI_API_KEY_3`, `GEMINI_API_KEYS` | none | Extra keys for the rotating pool (`*_KEYS` takes a comma-separated list) |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini generation model |
| `GEMINI_FALLBACK_MODEL` | none | Model tried when the primary fails |
| `GROQ_API_KEY` (+ numbered / `GROQ_API_KEYS`) | none | Groq keys for research chat, summaries, voice input and the gap tools backup |
| `GROQ_MODEL` / `GROQ_FAST_MODEL` | `openai/gpt-oss-120b` / `openai/gpt-oss-20b` | Groq models |
| `GROQ_TIMEOUT_SECONDS` | `25` | Groq request timeout |
| `GROQ_BACKUP` | `on` | Set to `off` to stop the gap tools from using Groq when Gemini fails |
| `OPENAI_API_KEY` | none | Last backup when Groq and Gemini fail (summaries, titles and gap tools; never embeddings) |
| `OPENAI_MODEL` | `gpt-6-luna` | OpenAI model |
| `OPENAI_TIMEOUT_SECONDS` | `60` | OpenAI request timeout |
| `OPENAI_BACKUP` | `on` | Set to `off` to never call OpenAI |
| `SUMMARIZATION_ENABLED` | `true` | Set to `false` to turn off per-paper summaries |
| `MAX_PARALLEL_PAPERS` | none | How many papers are summarized at once |
| `CORE_API_KEY` | none | Required by the CORE discovery source ([get a free key](https://core.ac.uk/services/api)) |
| `SEMANTIC_SCHOLAR_API_KEY` | none | Optional; raises Semantic Scholar's rate limits |

### Voice input

| Variable | Default | Description |
|---|---|---|
| `SPEECH_TRANSCRIPTION_ENABLED` | `true` | Server transcription (otherwise the browser's speech recognition is used) |
| `GROQ_STT_MODEL` | `whisper-large-v3-turbo` | Whisper model |
| `SPEECH_LANGUAGE` | `en` | ISO language code, or `auto` to detect it |
| `SPEECH_MAX_UPLOAD_MB` | `10` | Maximum audio upload size |

### File storage

PDFs and figure images go through `backend/file_storage.py`. The database stores short names such as `papers/x.pdf`, which are the same in both modes.

| Variable | Default | Description |
|---|---|---|
| `STORAGE_MODE` | `local` | `local`: folders on this computer. `r2`: a private Cloudflare R2 bucket |
| `R2_ACCOUNT_ID`, `R2_BUCKET` | (empty) | Cloudflare account ID and bucket name (`r2` only) |
| `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | (empty) | R2 API token with "Object Read & Write" for that bucket (`r2` only) |
| `R2_ENDPOINT_URL` | (empty) | Only if the dashboard shows another S3 address, for example for an EU bucket |

### Figures

| Variable | Default | Description |
|---|---|---|
| `FIGURE_EXTRACTION_ENABLED` | `true` | Extract charts, diagrams and images |
| `FIGURE_STORAGE_DIR` | `figures` | Where cropped PNGs are stored (relative to `backend/`) |
| `FIGURE_RENDER_DPI` | `200` | Render resolution |
| `FIGURE_MIN_SIZE_PX` | `150` | Smallest figure kept |
| `FIGURE_UNCAPTIONED_MIN_PAGE_SHARE` | `0.06` | Minimum page share for uncaptioned images |
| `FIGURE_MAX_PER_DOCUMENT` | `60` | Maximum number of figures per paper |
| `FIGURE_EMBEDDINGS_ENABLED` | `true` | Embed figures for search |
| `FIGURE_SEARCH_ENABLED` / `FIGURES_PER_DOCUMENT` | `true` / `2` | Show figures in results, and at most this many per paper |

### Accounts and email

| Variable | Default | Description |
|---|---|---|
| `AUTH_SESSION_DAYS` | `7` | How long a sign-in stays valid |
| `ADMIN_EMAIL`, `ADMIN_NAME`, `ADMIN_PASSWORD` | none | Used by `scripts/seed_admin.py` and `scripts/create_admin.py` (prefer hidden `getpass` interactive prompt over shell variables; no default password exists) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | none | Email for verification codes. Without `SMTP_HOST`, codes are printed in the backend console (development only). For Gmail, use an App Password. |

### Frontend

| Variable | Description |
|---|---|
| `VITE_API_BASE_URL` | Backend URL, e.g. `http://localhost:8000` (required). `/` means the same address as the website |

---

## Accounts and roles

| Role | Can do |
|---|---|
| **Guest** | Search the library (20 searches per hour), view tables and figures, use voice input. Nothing is saved. |
| **User** | Everything a guest can, plus saved chats (Recents), chat search, sharing, projects and the PDF analysis tools |
| **Admin** | Everything a user can, plus library discovery, downloads, document processing, research-gap settings and user management |

Sign-up on the website always creates normal `user` accounts, so collaborators can register independently without risking shared PostgreSQL roles. Create the first administrator in an approved non-production environment (`APP_ENV=development` or `staging`) using `python scripts/seed_admin.py`: it prompts interactively for email, full name, hidden password (`getpass`) + confirmation, and explicit `[y/N]` confirmation, and refuses to modify, promote, or overwrite existing accounts. Explicit administrative recovery is separated under `python scripts/seed_admin.py --recover` (or existing admins can manage roles from `/admin/users` via `PATCH /api/users/{id}`). Sign-in supports a password or a one-time code sent by email, and passwords can be reset by email.

---

## API overview

Full interactive documentation is available at `/docs` when the backend is running.

| Prefix | Access | Purpose |
|---|---|---|
| `/api/auth` | Public | Sign-up, sign-in, email codes, password reset, current user |
| `/api/search` | Public (guest quota) | Research search and per-paper summaries |
| `/api/tables`, `/api/figures` | Public | Table details and figure images |
| `/api/speech` | Public | Voice transcription |
| `/api/shared` | Public | Read-only shared chats |
| `/api/activity` | Signed in | Saved chats: list (with `?q=` search), open, rename, pin, delete, share |
| `/api/v1/quick-tools` | Signed in | Paper analysis, research gap and cross-paper tools |
| `/api/discovery`, `/api/downloads`, `/api/documents`, `/api/processing` | Admin | Library management |
| `/api/research-gap`, `/api/users` | Admin | Gap-analysis settings, user management |
| `/api/v1/agents/*`, `/api/v1/paper-batches*`, `/api/v1/research-context/packages*` | Signed in | Hierarchical multi-agent orchestration, 20-paper batches, and immutable context packages |
| `/health` | Public | Health check |

---

## Multi-Agent Orchestration Documentation

Ideoscribe includes a provider-neutral hierarchical multi-agent orchestration layer (Groq, SambaNova, OpenRouter, Gemini), parallel Exa + Brave + Tavily + Jina web research, bounded 20-paper batch processing, hierarchical gap synthesis, and SHA-256 immutable research context handoffs:

- [1. Multi-Agent Architecture & Model Routing](docs/01_MULTI_AGENT_ARCHITECTURE_AND_ROUTING.md)
- [2. Search, Paper Batch & Context Handoff Workflows](docs/02_SEARCH_BATCH_AND_CONTEXT_WORKFLOWS.md)
- [3. Environment Setup & API Reference](docs/03_SETUP_AND_API_REFERENCE.md)
- [4. Testing, Troubleshooting & Implementation Status](docs/04_TESTING_TROUBLESHOOTING_AND_STATUS.md)

---

## Testing and evaluation

```bash
cd backend
pytest                    # unit tests (integration tests are skipped by default)
pytest -m integration     # needs a live PostgreSQL and API keys
python evaluation/run_eval.py   # retrieval quality against evaluation/eval_dataset.json
```

```bash
cd frontend
npm run lint
```

`backend/scripts/manual_checks/` contains one-off scripts for checking individual parts (sources, PDF extraction, embeddings and so on) by hand.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `VITE_API_BASE_URL is not configured` | Create `frontend/.env` with `VITE_API_BASE_URL=http://localhost:8000` and restart `npm run dev`. |
| `GEMINI_API_KEY is missing` at startup | Add the key to `backend/.env`. |
| `type "vector" does not exist` during migrations | Install pgvector on the PostgreSQL server, then rerun `alembic upgrade head`. |
| Browser shows CORS errors | Serve the frontend from `localhost:5173`, or add your origin to `allow_origins` in `backend/main.py`. |
| Verification emails never arrive | Without SMTP settings, codes are printed in the backend console. For Gmail, use an App Password, not your account password. |
| Searches return nothing | The library is empty or unprocessed. See [Building the paper library](#building-the-paper-library). |
| Documents stuck in "processing" | Run `python -m ingestion.batch`; it recovers jobs stuck for more than 30 minutes. |
| First search is slow | The cross-encoder model downloads and loads on first use; startup warm-up normally covers this. |
