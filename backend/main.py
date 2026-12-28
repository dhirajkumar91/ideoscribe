
import os
import sys
import threading
from contextlib import asynccontextmanager

import file_storage
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes.search import router as search_router
from api.routes.discovery import router as discovery_router
from api.routes.documents import router as documents_router
from api.routes.downloads import router as downloads_router
from api.routes.processing import router as processing_router
from api.routes.table_details import router as table_details_router
from api.routes.figures import router as figures_router
from api.routes.research_gap import router as research_gap_router
from api.routes.quick_tools import router as quick_tools_router
from api.routes.activity import router as activity_router
from api.routes.research_workspace import router as research_workspace_router
from api.routes.gap_investigation import router as gap_investigation_router
from api.routes.gap_development import router as gap_development_router
from api.routes.copilot import router as copilot_router
from api.routes.orchestration import router as orchestration_router
from api.routes.research_lifecycle import router as research_lifecycle_router
from api.routes.environments import router as environments_router
from api.routes.datasets import router as datasets_router
from api.routes.model_workspace import router as model_workspace_router
from api.routes.code_workspace import router as code_workspace_router
from api.routes.execution import router as execution_router
from api.routes.experiment_tracking import router as experiment_tracking_router
from api.routes.evaluation import router as evaluation_router
from api.routes.manuscript import router as manuscript_router
from api.routes.speech import router as speech_router
from api.routes.auth import router as auth_router
from api.routes.users import router as users_router
from api.routes.shared import router as shared_router
from auth.dependencies import get_current_user, require_admin
from usage_tracking import UsageActionMiddleware

# Authorization by router:
# * open to guests: search (not saved to Recents; guests have an hourly quota),
#   tables, figures and voice input, so the search page works without an account;
# * signed in: Recents (activity) and the file-upload analysis tools;
# * admin: library management (discovery, downloads, documents, processing,
#   research-gap settings) and users.
# /, /health, /api/auth/* (sign-up, sign-in, codes, reset) and /api/shared/{token}
# are public.
SIGNED_IN = [Depends(get_current_user)]
ADMIN_ONLY = [Depends(require_admin)]


def _warm_up_search_stack():
    """Best-effort background warm-up of the CPU-bound search stack.

    Runs in a daemon thread at startup so the first user search does
    not pay cross-encoder model loading; failures are logged by the
    warm-up helpers and never block or crash application startup.
    """
    try:
        from retrieval.reranker import warm_up as warm_up_reranker

        warm_up_reranker()
    except Exception as exc:  # noqa: BLE001 - startup must stay available
        print(f"[STARTUP WARM-UP FAILED] reranker: {exc}")

    try:
        from embeddings.gemini import get_embeddings

        get_embeddings().warm_up()
    except Exception as exc:  # noqa: BLE001 - startup must stay available
        print(f"[STARTUP WARM-UP FAILED] embedding client: {exc}")


def _run_execution_worker():
    """Run queued sandbox jobs (code test-runs and experiments) in the background.

    Queued jobs wait until a worker claims them. The worker runs code only in
    Docker, so it starts only when Docker is available on this machine; on a
    host without Docker the jobs are refused at submission with a clear message.
    Set EXECUTION_WORKER=off to run the worker elsewhere instead.

    Docker may be slow or not running yet when the API starts, and a database
    hiccup can stop the loop, so the worker keeps retrying instead of giving up
    for good (which left queued jobs waiting forever).
    """
    import time

    retry_seconds = 30
    waiting_reported = False
    while True:
        try:
            from execution.jobs.worker import ExecutionWorker

            worker = ExecutionWorker()
            caps = worker._executor.detect_capabilities()
            if not caps.get("overall_available"):
                if not waiting_reported:
                    reasons = "; ".join(caps.get("missing_requirements") or ["container runtime unavailable"])
                    print(
                        f"[EXECUTION WORKER] Waiting for Docker: {reasons}. "
                        f"Checking again every {retry_seconds} s."
                    )
                    waiting_reported = True
                time.sleep(retry_seconds)
                continue
            waiting_reported = False
            print(f"[EXECUTION WORKER] Started ({worker.worker_id}); running queued code jobs in Docker.")
            worker.run_loop()
        except Exception as exc:  # noqa: BLE001 - the API must stay available
            print(f"[EXECUTION WORKER] Stopped by an error, restarting in {retry_seconds} s: {exc}")
            time.sleep(retry_seconds)


@asynccontextmanager
async def lifespan(app):
    from auth.email_sender import smtp_configured
    from research_core.redis_client import close_redis_client, get_redis_manager

    # Stop here with a clear message if STORAGE_MODE=r2 is missing its keys.
    file_storage.check_settings()

    # Non-blocking Redis/Upstash validation; degrades cleanly when unset/offline.
    get_redis_manager().validate_startup()

    if not smtp_configured():
        print(
            "[EMAIL] Not configured: verification codes will be printed here instead of emailed. "
            "Set SMTP_HOST, SMTP_USER and SMTP_PASSWORD in backend/.env to send real email."
        )
    threading.Thread(
        target=_warm_up_search_stack,
        name="search-stack-warm-up",
        daemon=True,
    ).start()
    if os.getenv("EXECUTION_WORKER", "auto").strip().lower() not in {"off", "0", "false"} and "pytest" not in sys.modules:
        threading.Thread(target=_run_execution_worker, name="execution-worker", daemon=True).start()
    try:
        yield
    finally:
        close_redis_client()


app = FastAPI(
    title="Ideoscribe API",
    description="Research paper discovery and semantic retrieval API.",
    version="1.0.0",
    lifespan=lifespan,
)


def cors_origins():
    """Website addresses allowed to call the API (CORS_ORIGINS, comma separated)."""
    configured = os.getenv("CORS_ORIGINS", "").split(",")
    origins = [origin.strip().rstrip("/") for origin in configured if origin.strip()]
    return origins or ["http://localhost:5173", "http://127.0.0.1:5173"]


# CORS configuration for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Lets the chat read a library PDF's file name when handing it to a paper tool.
    expose_headers=["Content-Disposition"],
)

# Groups the AI tokens used by one request (see usage_tracking.py)
app.add_middleware(UsageActionMiddleware)


# Authentication (public: register, login; signed in: me, logout)
app.include_router(
    auth_router,
    prefix="/api/auth",
    tags=["Authentication"],
)

# Shared chats: public, read-only links (no sign-in)
app.include_router(
    shared_router,
    prefix="/api/shared",
    tags=["Shared Chats"],
)

# User management (admin)
app.include_router(
    users_router,
    prefix="/api/users",
    tags=["User Management"],
    dependencies=ADMIN_ONLY,
)


# Semantic Search API
app.include_router(
    search_router,
    prefix="/api/search",
    tags=["Research Search"],
)


# Multi-source Discovery API
app.include_router(
    discovery_router,
    prefix="/api/discovery",
    tags=["Research Paper Discovery"],
    dependencies=ADMIN_ONLY,
)


# Document Management API
app.include_router(
    documents_router,
    prefix="/api/documents",
    tags=["Document Management"],
    dependencies=ADMIN_ONLY,
)


# PDF Downloads API
app.include_router(
    downloads_router,
    prefix="/api/downloads",
    tags=["PDF Downloads"],
    dependencies=ADMIN_ONLY,
)


# Document Processing API
app.include_router(
    processing_router,
    prefix="/api/processing",
    tags=["Document Processing"],
    dependencies=ADMIN_ONLY,
)

app.include_router(
    table_details_router,
    prefix="/api/tables",
    tags=["Table Details"],
)

app.include_router(
    figures_router,
    prefix="/api/figures",
    tags=["Figures"],
)


# Recents: saved research sessions for the sidebar
app.include_router(
    activity_router,
    prefix="/api/activity",
    tags=["Recent Activity"],
    dependencies=SIGNED_IN,
)


# Root endpoint
@app.get("/")
def home():
    return {
        "message": "Welcome to Ideoscribe API",
        "status": "running",
        "docs": "/docs",
    }


# Health Check
@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }


# Research Gap Configuration API
app.include_router(
    research_gap_router,
    prefix="/api/research-gap",
    tags=["Research Gap Analysis"],
    dependencies=ADMIN_ONLY,
)

app.include_router(
    quick_tools_router,
    prefix="/api/v1/quick-tools",
    tags=["Quick Tools"],
    dependencies=SIGNED_IN,
)

# Research-only workspace sync, report, note, and conversation APIs.
app.include_router(
    research_workspace_router,
    prefix="/api/v1/research",
    tags=["Research Workspace"],
)

# Interactive research gap investigation, versioning, verification, and lifecycle handoff APIs.
app.include_router(
    gap_investigation_router,
    prefix="/api/v1/research",
    tags=["Research Gap Investigation"],
)

# Verified research gap 7-stage development workspace APIs.
app.include_router(
    gap_development_router,
    prefix="/api/v1/research",
    tags=["Gap Research Development"],
)

# Shared Stage 1-3 AI Research Co-pilot, evidence search, and versioned revisions.
app.include_router(
    copilot_router,
    prefix="/api/v1/research",
    tags=["Research Co-pilot"],
)

# Multi-provider diagnostics, hierarchical LangGraph tasks, batches, and context packages.
app.include_router(
    orchestration_router,
    prefix="/api/v1",
    tags=["Multi-Agent Orchestration"],
    dependencies=SIGNED_IN,
)

# Phase 1 research lifecycle APIs (gap verification, hypotheses, solution designs, methodologies).
app.include_router(
    research_lifecycle_router,
    prefix="/api",
    tags=["Research Lifecycle"],
    dependencies=SIGNED_IN,
)

# Phase 2 research environment manager APIs.
app.include_router(
    environments_router,
    prefix="/api",
    tags=["Research Environments"],
    dependencies=SIGNED_IN,
)

# Phase 3 dataset intelligence and management APIs.
app.include_router(
    datasets_router,
    prefix="/api",
    tags=["Datasets"],
    dependencies=SIGNED_IN,
)

# Phase 4 custom model workspace and architecture design APIs.
app.include_router(
    model_workspace_router,
    prefix="/api",
    tags=["Model Architectures"],
    dependencies=SIGNED_IN,
)

# Phase 5 AI code generation and editable research code workspace APIs.
app.include_router(
    code_workspace_router,
    prefix="/api",
    tags=["Code Workspace"],
    dependencies=SIGNED_IN,
)

# Phase 6 sandboxed model execution APIs (jobs run strictly inside isolated worker containers).
app.include_router(
    execution_router,
    prefix="/api",
    tags=["Sandboxed Execution"],
    dependencies=SIGNED_IN,
)

# Phase 7 experiment tracking, immutable configs, runs, metrics, lineage, and reproducibility APIs.
app.include_router(
    experiment_tracking_router,
    prefix="/api",
    tags=["Experiment Tracking"],
    dependencies=SIGNED_IN,
)

# Phase 8 evaluation, statistical analysis, ablation, error analysis, robustness, and HPO APIs.
app.include_router(
    evaluation_router,
    prefix="/api",
    tags=["Evaluation & Optimization"],
    dependencies=SIGNED_IN,
)

# Phase 9 research manuscript generation, validation, review, and export APIs.
app.include_router(
    manuscript_router,
    prefix="/api",
    tags=["Research Manuscripts"],
    dependencies=SIGNED_IN,
)

app.include_router(
    speech_router,
    prefix="/api/speech",
    tags=["Voice Input"],
)
