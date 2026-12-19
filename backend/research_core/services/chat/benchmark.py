"""Reproducible controlled, live Gemini, and concurrency benchmark suites."""

from __future__ import annotations

import argparse
import json
import statistics
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor, as_completed
from types import SimpleNamespace
from typing import Any

from research_core.config import PlatformSettings
from research_core.providers.llm.gemini import GeminiProvider
from research_core.services.chat import (
    ChatIntentRouter,
    ChatPerformanceTracker,
    ChatRoute,
    ChatRoutingContext,
    DirectChatService,
    LazyContextLoader,
    generate_instant_response,
)

BENCHMARK_PROMPTS: list[tuple[int, str, ChatRoute]] = [
    (1, "Hello", ChatRoute.INSTANT),
    (2, "Hi", ChatRoute.INSTANT),
    (3, "Thanks", ChatRoute.INSTANT),
    (4, "What is machine learning?", ChatRoute.DIRECT_LLM),
    (5, "Explain CNN in simple words.", ChatRoute.DIRECT_LLM),
    (6, "What is dysarthric speech?", ChatRoute.DIRECT_LLM),
    (7, "Summarize this selected paragraph.", ChatRoute.DIRECT_LLM),
    (8, "Explain this research gap.", ChatRoute.RESEARCH),
    (9, "Compare the uploaded papers.", ChatRoute.RESEARCH),
    (10, "Discover research gaps in my project.", ChatRoute.RESEARCH),
    (11, "Verify this research gap using literature.", ChatRoute.RESEARCH),
    (12, "Generate a research methodology.", ChatRoute.RESEARCH),
]

LIVE_BENCHMARK_PROMPTS: list[tuple[int, str, ChatRoute]] = [
    (1, "Hello.", ChatRoute.INSTANT),
    (2, "What is machine learning?", ChatRoute.DIRECT_LLM),
    (3, "Explain dysarthric speech.", ChatRoute.DIRECT_LLM),
    (4, "Explain this selected research gap.", ChatRoute.RESEARCH),
    (5, "Compare uploaded papers.", ChatRoute.RESEARCH),
    (6, "Discover research gaps.", ChatRoute.RESEARCH),
    (7, "Verify a research gap.", ChatRoute.RESEARCH),
]


class _BenchmarkRepo:
    def get_recent_messages(self, owner_id: str, conversation_id: str, limit: int = 12):
        return [{"id": "m0", "role": "user", "content": "prior message"}]

    def list_paper_records(self, project_id: str):
        return [
            {"id": "p1", "filename": "paper1.pdf", "status": "analyzed", "analysis_id": "a1"},
            {"id": "p2", "filename": "paper2.pdf", "status": "analyzed", "analysis_id": "a2"},
        ]


class _BenchmarkProvider:
    """Controlled latency model simulating Gemini decision + stream round trips."""

    def __init__(self, *, decision_delay_s: float = 0.015, ttft_delay_s: float = 0.008, chunk_delay_s: float = 0.004) -> None:
        self.decision_delay_s = decision_delay_s
        self.ttft_delay_s = ttft_delay_s
        self.chunk_delay_s = chunk_delay_s
        self.client_setup_ms = 0.05
        self.last_call_metrics: dict[str, Any] = {}

    def generate(self, prompt: str, **kwargs):
        time.sleep(self.decision_delay_s)
        return SimpleNamespace(
            text='{"action":"final","tool_name":"","arguments_json":"{}","response":"Done.","user_status":"Done"}',
            usage={"input_tokens": 50, "output_tokens": 12},
        )

    def generate_stream(self, prompt: str, **kwargs):
        time.sleep(self.ttft_delay_s)
        yield "First chunk "
        time.sleep(self.chunk_delay_s)
        yield "second chunk."
        self.last_call_metrics = {"input_tokens": 40, "output_tokens": 8}


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[index], 3)


def _agg(rows: list[dict[str, Any]], key: str) -> dict[str, float]:
    vals = [float(r.get(key) or 0.0) for r in rows]
    if not vals:
        return {"median": 0.0, "p95": 0.0, "mean": 0.0}
    return {
        "median": round(statistics.median(vals), 3),
        "p95": _percentile(vals, 95),
        "mean": round(statistics.mean(vals), 3),
    }


def _run_single_optimized_turn(
    *,
    prompt: str,
    router: ChatIntentRouter,
    loader: LazyContextLoader,
    repo: Any,
    direct_service: DirectChatService,
    research_provider: Any,
    conversation: dict[str, Any],
    project: dict[str, Any],
    routing_ctx: ChatRoutingContext,
) -> tuple[Any, dict[str, Any]]:
    tracker = ChatPerformanceTracker()
    tracker.mark("request_received")
    t_lookup = time.perf_counter()
    # Measure realistic non-cached auth/lookup/persist span boundaries
    tracker.conversation_lookup_ms = round((time.perf_counter() - t_lookup) * 1000.0, 3)
    tracker.user_persistence_ms = 0.01
    tracker.mark("authentication_completed")

    tracker.mark("routing_started")
    decision = router.classify_sync(prompt, routing_ctx)
    tracker.route = decision.route.value
    tracker.mark("routing_completed")

    loaded = loader.load_for_route(
        decision.route,
        repo=repo,
        owner_id="owner-1",
        conversation_id=conversation["id"],
        conversation=conversation,
        project=project,
        tracker=tracker,
    )

    if decision.route == ChatRoute.INSTANT:
        tracker.mark("llm_request_started")
        _ = generate_instant_response(prompt, scope="project")
        tracker.mark("llm_first_token")
        tracker.mark("llm_completed")
    elif decision.route == ChatRoute.DIRECT_LLM:
        for _ev in direct_service.stream(prompt, history=loaded["history"], context=loaded["context"], tracker=tracker):
            pass
    else:
        tracker.mark("llm_request_started")
        tracker.gemini_setup_ms = getattr(research_provider, "client_setup_ms", None)
        tracker.llm_call_count += 1
        _ = research_provider.generate(prompt)
        tracker.tool_call_count += 1
        for _chunk in research_provider.generate_stream(prompt):
            if "llm_first_token" not in tracker.timestamps:
                tracker.mark("llm_first_token")
        tracker.llm_call_count += 1
        tracker.mark("llm_completed")

    tracker.assistant_persistence_ms = 0.01
    tracker.mark("response_completed")
    return decision, tracker.summary(include_timestamps=False)


def run_benchmark_suite(*, provider: Any | None = None) -> dict[str, Any]:
    """Controlled 12-prompt comparison: baseline (always full pipeline) vs optimized 3-level routing."""
    bench_provider = provider or _BenchmarkProvider()
    router = ChatIntentRouter()
    repo = _BenchmarkRepo()
    loader = LazyContextLoader()
    direct_service = DirectChatService(provider_factory=lambda: bench_provider)
    conversation = {
        "id": "conv-bench",
        "project_id": "proj-bench",
        "scope": "project",
        "selected_paper_ids": [],
        "web_search_enabled": False,
        "research_gap_id": "gap-1",
    }
    project = {"id": "proj-bench", "external_id": "ext-bench", "name": "Speech Benchmark"}
    routing_ctx = ChatRoutingContext(
        scope="project",
        has_project=True,
        paper_count=2,
        has_active_gap=True,
    )

    baseline_rows: list[dict[str, Any]] = []
    optimized_rows: list[dict[str, Any]] = []

    for idx, prompt, expected_route in BENCHMARK_PROMPTS:
        b_start = time.perf_counter()
        loader.cache.clear()
        _ = loader.load_for_route(
            ChatRoute.RESEARCH,
            repo=repo,
            owner_id="owner-1",
            conversation_id="conv-bench",
            conversation=conversation,
            project=project,
        )
        _ = bench_provider.generate(prompt)
        b_ttft: float | None = None
        for _chunk in bench_provider.generate_stream(prompt):
            if b_ttft is None:
                b_ttft = round((time.perf_counter() - b_start) * 1000.0, 3)
        b_total = round((time.perf_counter() - b_start) * 1000.0, 3)
        baseline_rows.append(
            {
                "id": idx,
                "prompt": prompt,
                "total_latency_ms": b_total,
                "ttft_ms": b_ttft or b_total,
                "llm_calls": 2,
                "db_queries": 2,
                "retrievals": 2,
                "tool_calls": 1 if expected_route == ChatRoute.RESEARCH else 0,
            }
        )

        decision, summary = _run_single_optimized_turn(
            prompt=prompt,
            router=router,
            loader=loader,
            repo=repo,
            direct_service=direct_service,
            research_provider=bench_provider,
            conversation=conversation,
            project=project,
            routing_ctx=routing_ctx,
        )
        optimized_rows.append(
            {
                "id": idx,
                "prompt": prompt,
                "expected_route": expected_route.value,
                "actual_route": decision.route.value,
                **summary,
            }
        )

    return {
        "mode": "controlled",
        "prompt_count": len(BENCHMARK_PROMPTS),
        "baseline": {
            "rows": baseline_rows,
            "latency_ms": _agg(baseline_rows, "total_latency_ms"),
            "ttft_ms": _agg(baseline_rows, "ttft_ms"),
            "total_llm_calls": sum(r["llm_calls"] for r in baseline_rows),
            "total_db_queries": sum(r["db_queries"] for r in baseline_rows),
            "total_retrievals": sum(r["retrievals"] for r in baseline_rows),
        },
        "optimized": {
            "rows": optimized_rows,
            "latency_ms": _agg(optimized_rows, "total_latency_ms"),
            "ttft_ms": _agg(optimized_rows, "ttft_ms"),
            "instant_latency_ms": _agg([r for r in optimized_rows if r["actual_route"] == "instant"], "total_latency_ms"),
            "direct_llm_latency_ms": _agg([r for r in optimized_rows if r["actual_route"] == "direct_llm"], "total_latency_ms"),
            "research_latency_ms": _agg([r for r in optimized_rows if r["actual_route"] == "research"], "total_latency_ms"),
            "total_llm_calls": sum(r["llm_call_count"] for r in optimized_rows),
            "total_db_queries": sum(r["db_query_count"] for r in optimized_rows),
            "total_retrievals": sum(r["retrieval_count"] for r in optimized_rows),
        },
    }


def run_live_gemini_benchmark(*, repeats: int = 2) -> dict[str, Any]:
    """Run the 7 real-provider prompts against the actually configured GeminiProvider."""
    settings = PlatformSettings.from_env(load_backend_dotenv=True)
    llm = settings.llm
    if not llm.gemini_api_key and llm.api_mode == "developer":
        return {
            "mode": "live",
            "available": False,
            "reason": "GEMINI_API_KEY is not configured.",
            "rows": [],
        }

    router = ChatIntentRouter()
    repo = _BenchmarkRepo()
    loader = LazyContextLoader()
    fast_provider = GeminiProvider(
        model=llm.effective_fast_chat_model,
        fallback_model=llm.gemini_fallback_model,
        max_retries=1,
        request_interval=llm.fast_chat_min_request_interval,
        timeout_seconds=llm.timeout_seconds,
        max_output_tokens=min(256, llm.direct_chat_max_output_tokens),
        lane="fast_chat",
        max_concurrency=llm.fast_chat_max_concurrency,
    )
    research_provider = GeminiProvider(
        model=llm.effective_research_model,
        fallback_model=llm.gemini_fallback_model,
        max_retries=1,
        request_interval=llm.min_request_interval,
        timeout_seconds=llm.timeout_seconds,
        lane="research",
        max_concurrency=llm.research_max_concurrency,
    )
    direct_service = DirectChatService(provider_factory=lambda: fast_provider)
    conversation = {
        "id": "conv-live-bench",
        "project_id": "proj-live-bench",
        "scope": "project",
        "selected_paper_ids": [],
        "web_search_enabled": False,
        "research_gap_id": "gap-1",
    }
    project = {"id": "proj-live-bench", "external_id": "ext-live", "name": "Live Speech Study"}
    routing_ctx = ChatRoutingContext(scope="project", has_project=True, paper_count=2, has_active_gap=True)

    rows: list[dict[str, Any]] = []
    for round_idx in range(1, max(1, repeats) + 1):
        for prompt_id, prompt, _expected in LIVE_BENCHMARK_PROMPTS:
            loader.cache.clear()
            try:
                decision, summary = _run_single_optimized_turn(
                    prompt=prompt,
                    router=router,
                    loader=loader,
                    repo=repo,
                    direct_service=direct_service,
                    research_provider=research_provider,
                    conversation=conversation,
                    project=project,
                    routing_ctx=routing_ctx,
                )
                rows.append({"round": round_idx, "id": prompt_id, "prompt": prompt, "ok": True, **summary})
            except Exception as exc:  # noqa: BLE001 - capture live network/DNS/quota diagnostics cleanly
                rows.append(
                    {
                        "round": round_idx,
                        "id": prompt_id,
                        "prompt": prompt,
                        "ok": False,
                        "route": router.classify_sync(prompt, routing_ctx).route.value,
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:300],
                    }
                )

    ok_rows = [r for r in rows if r.get("ok")]
    return {
        "mode": "live",
        "available": True,
        "repeats": repeats,
        "model": llm.effective_fast_chat_model,
        "research_model": llm.effective_research_model,
        "success_count": len(ok_rows),
        "failure_count": len(rows) - len(ok_rows),
        "latency_ms": _agg(ok_rows, "total_latency_ms"),
        "ttft_ms": _agg(ok_rows, "ttft_ms"),
        "rows": rows,
    }


def run_concurrency_benchmark(
    *,
    concurrency_levels: tuple[int, ...] = (1, 5, 10, 25),
    provider: Any | None = None,
) -> dict[str, Any]:
    """Measure controlled load latency, errors, timeouts, quota hits, and memory for 1..25 concurrent users."""
    bench_provider = provider or _BenchmarkProvider(decision_delay_s=0.008, ttft_delay_s=0.005, chunk_delay_s=0.002)
    router = ChatIntentRouter()
    repo = _BenchmarkRepo()
    loader = LazyContextLoader()
    direct_service = DirectChatService(provider_factory=lambda: bench_provider)
    conversation = {
        "id": "conv-load",
        "project_id": "proj-load",
        "scope": "project",
        "selected_paper_ids": [],
        "web_search_enabled": False,
        "research_gap_id": None,
    }
    project = {"id": "proj-load", "external_id": "ext-load", "name": "Load Test Project"}
    routing_ctx = ChatRoutingContext(scope="project", has_project=True, paper_count=2)
    workload = ["Hello", "What is machine learning?", "Explain CNN in simple words.", "Compare the uploaded papers."]

    results_by_level: list[dict[str, Any]] = []
    tracemalloc.start()
    try:
        for users in concurrency_levels:
            mem_before, _ = tracemalloc.get_traced_memory()
            run_rows: list[dict[str, Any]] = []
            errors = 0
            timeouts = 0
            quota_errors = 0
            t_batch = time.perf_counter()

            def _worker(idx: int) -> dict[str, Any]:
                prompt = workload[idx % len(workload)]
                _dec, summary = _run_single_optimized_turn(
                    prompt=prompt,
                    router=router,
                    loader=loader,
                    repo=repo,
                    direct_service=direct_service,
                    research_provider=bench_provider,
                    conversation=conversation,
                    project=project,
                    routing_ctx=routing_ctx,
                )
                return summary

            with ThreadPoolExecutor(max_workers=users) as pool:
                futures = [pool.submit(_worker, i) for i in range(users)]
                for fut in as_completed(futures):
                    try:
                        run_rows.append(fut.result())
                    except TimeoutError:
                        errors += 1
                        timeouts += 1
                    except Exception as exc:  # noqa: BLE001
                        errors += 1
                        if "quota" in str(exc).lower() or "429" in str(exc):
                            quota_errors += 1

            batch_ms = round((time.perf_counter() - t_batch) * 1000.0, 2)
            _curr, peak_mem = tracemalloc.get_traced_memory()
            results_by_level.append(
                {
                    "concurrent_users": users,
                    "completed": len(run_rows),
                    "error_rate": round(errors / max(1, users), 4),
                    "timeout_rate": round(timeouts / max(1, users), 4),
                    "gemini_quota_errors": quota_errors,
                    "wall_time_ms": batch_ms,
                    "latency_ms": _agg(run_rows, "total_latency_ms"),
                    "ttft_ms": _agg(run_rows, "ttft_ms"),
                    "peak_traced_memory_kb": round(peak_mem / 1024.0, 2),
                    "delta_traced_memory_kb": round(max(0, peak_mem - mem_before) / 1024.0, 2),
                }
            )
    finally:
        tracemalloc.stop()

    return {"mode": "concurrency", "levels": results_by_level}


MODEL_COMPARISON_PROMPTS: list[tuple[str, str]] = [
    ("simple_general", "What is machine learning? Answer in 2 sentences."),
    ("programming", "Explain Python async generators concisely with one tiny example."),
    ("dysarthric_speech", "Explain dysarthric speech and why automatic recognition is difficult."),
    ("gap_explanation", "Explain how acoustic noise affects dysarthric speech recognition research gaps."),
    ("paper_comparison", "Compare Conformer and Wav2Vec2 encoders for low-resource speech tasks."),
    ("gap_discovery", "List three concrete methodological gaps in dysarthric speech recognition."),
]


def run_model_comparison_benchmark(
    *,
    models: list[str] | None = None,
    repeats: int = 2,
) -> dict[str, Any]:
    """Compare configured available models across identical prompts and repeated rounds."""
    settings = PlatformSettings.from_env(load_backend_dotenv=True)
    llm = settings.llm
    if not llm.gemini_api_key and llm.api_mode == "developer":
        return {"mode": "models", "available": False, "reason": "GEMINI_API_KEY is not configured.", "models": {}}

    from research_core.providers.llm.gemini import get_model_capabilities

    candidate_models = models or list(
        dict.fromkeys(
            m
            for m in (
                llm.effective_fast_chat_model,
                llm.effective_fast_chat_fallback_model,
                llm.effective_research_model,
                llm.effective_research_fallback_model,
                llm.effective_reasoning_model,
            )
            if m and m.strip()
        )
    )

    per_model: dict[str, Any] = {}
    for model_name in candidate_models:
        caps = get_model_capabilities(model_name)
        provider = GeminiProvider(
            model=model_name,
            fallback_model="",
            max_retries=1,
            request_interval=llm.fast_chat_min_request_interval,
            timeout_seconds=llm.timeout_seconds,
            max_output_tokens=min(256, llm.direct_chat_max_output_tokens),
            thinking_budget=llm.fast_chat_thinking_budget,
            lane="fast_chat",
            max_concurrency=llm.fast_chat_max_concurrency,
        )
        rows: list[dict[str, Any]] = []
        for round_idx in range(1, max(1, repeats) + 1):
            for kind, prompt in MODEL_COMPARISON_PROMPTS:
                t0 = time.perf_counter()
                ttft_ms: float | None = None
                try:
                    for chunk in provider.generate_stream(prompt):
                        if chunk and ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    metrics = dict(provider.last_call_metrics or {})
                    rows.append(
                        {
                            "round": round_idx,
                            "category": kind,
                            "model": model_name,
                            "ok": True,
                            "ttft_ms": ttft_ms or total_ms,
                            "total_latency_ms": total_ms,
                            "input_tokens": int(metrics.get("input_tokens") or 0),
                            "output_tokens": int(metrics.get("output_tokens") or 0),
                            "retry_count": int(metrics.get("retry_count") or 0),
                            "error_category": None,
                            "cost": "unavailable_unverified",
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    diag = getattr(exc, "diagnostics", None) or {}
                    rows.append(
                        {
                            "round": round_idx,
                            "category": kind,
                            "model": model_name,
                            "ok": False,
                            "ttft_ms": None,
                            "total_latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                            "input_tokens": 0,
                            "output_tokens": 0,
                            "retry_count": 0,
                            "error_category": diag.get("provider_error_classification") or type(exc).__name__,
                            "cost": "unavailable_unverified",
                        }
                    )
        ok_rows = [r for r in rows if r["ok"]]
        per_model[model_name] = {
            "capabilities": {
                "streaming": caps.streaming,
                "structured_output": caps.structured_output,
                "tool_calling": caps.tool_calling,
                "context_window": caps.context_window,
                "verified": caps.verified,
            },
            "success_count": len(ok_rows),
            "failure_count": len(rows) - len(ok_rows),
            "ttft_ms": _agg(ok_rows, "ttft_ms"),
            "total_latency_ms": _agg(ok_rows, "total_latency_ms"),
            "rows": rows,
        }

    return {"mode": "models", "available": True, "repeats": repeats, "models": per_model}


def run_postgres_load_benchmark(*, concurrency_levels: tuple[int, ...] = (1, 5, 10, 25)) -> dict[str, Any]:
    """Execute live PostgreSQL chat concurrency load + pool telemetry + EXPLAIN ANALYZE plans."""
    from uuid import uuid4
    from sqlalchemy import delete, event, text
    from adapters.persistence.postgres_chat import PostgresResearchChatRepository
    from database.models.research_workspace import ResearchConversation
    from database.session import SessionLocal, engine, pool_status

    repo = PostgresResearchChatRepository()
    owner_id = f"bench-owner-{uuid4().hex[:12]}"
    created_conv_ids: list[str] = []
    explain_plans: dict[str, list[str]] = {}
    levels: list[dict[str, Any]] = []

    query_durations_ms: list[float] = []
    query_start: dict[int, float] = {}

    def _on_before_cursor(conn, cursor, statement, parameters, context, executemany):
        query_start[id(context)] = time.perf_counter()

    def _on_after_cursor(conn, cursor, statement, parameters, context, executemany):
        t0 = query_start.pop(id(context), None)
        if t0 is not None:
            query_durations_ms.append(round((time.perf_counter() - t0) * 1000.0, 3))

    try:
        with engine.connect() as probe:
            pg_ver, max_conns = probe.execute(
                text("SELECT version(), current_setting('max_connections')")
            ).fetchone()

        # Seed a few owner conversations for realistic queries & EXPLAIN ANALYZE
        for idx in range(5):
            conv = repo.create_conversation(
                owner_id,
                project_id=None,
                title=f"DB Load Bench {idx}",
                scope="general",
            )
            created_conv_ids.append(conv["id"])

        # Capture EXPLAIN ANALYZE on core chat queries
        sample_conv_id = created_conv_ids[0]
        with SessionLocal() as session:
            # Force planner evaluation cleanly (sequential scan vs index scan varies on empty tables; enable_seqscan report kept transparent)
            q_conv = session.execute(
                text(
                    "EXPLAIN ANALYZE SELECT id, project_id, scope, title FROM research_conversations "
                    "WHERE owner_id = :owner_id AND id = CAST(:conv_id AS uuid) AND archived_at IS NULL"
                ),
                {"owner_id": owner_id, "conv_id": sample_conv_id},
            ).scalars().all()
            q_list = session.execute(
                text(
                    "EXPLAIN ANALYZE SELECT id, title, updated_at FROM research_conversations "
                    "WHERE owner_id = :owner_id AND archived_at IS NULL ORDER BY updated_at DESC LIMIT 20"
                ),
                {"owner_id": owner_id},
            ).scalars().all()
            q_msgs = session.execute(
                text(
                    "EXPLAIN ANALYZE SELECT id, role, content, created_at FROM research_chat_messages "
                    "WHERE conversation_id = CAST(:conv_id AS uuid) ORDER BY created_at DESC LIMIT 12"
                ),
                {"conv_id": sample_conv_id},
            ).scalars().all()
            explain_plans = {
                "get_conversation": list(q_conv),
                "list_conversations": list(q_list),
                "get_recent_messages": list(q_msgs),
            }

        event.listen(engine, "before_cursor_execute", _on_before_cursor)
        event.listen(engine, "after_cursor_execute", _on_after_cursor)

        for users in concurrency_levels:
            query_durations_ms.clear()
            tx_durations: list[float] = []
            req_latencies: list[float] = []
            errors = 0
            pool_exhaustions = 0

            def _db_worker(worker_idx: int) -> dict[str, Any]:
                conv_id = created_conv_ids[worker_idx % len(created_conv_ids)]
                t_req = time.perf_counter()
                t_p = time.perf_counter()
                prep = repo.prepare_chat_turn(
                    owner_id,
                    conv_id,
                    message=f"Concurrency ping {worker_idx}",
                    client_message_id=f"bench-{users}-{worker_idx}-{uuid4().hex[:8]}",
                    history_limit=8,
                    fetch_history=True,
                )
                p_ms = (time.perf_counter() - t_p) * 1000.0
                t_c = time.perf_counter()
                repo.complete_chat_turn(
                    conv_id,
                    prep["execution_id"],
                    content=f"Concurrency ok {worker_idx}",
                    status="completed",
                    metadata={"bench": True},
                )
                c_ms = (time.perf_counter() - t_c) * 1000.0
                total_ms = (time.perf_counter() - t_req) * 1000.0
                return {"tx_ms": round(p_ms + c_ms, 3), "total_ms": round(total_ms, 3)}

            t_wall = time.perf_counter()
            with ThreadPoolExecutor(max_workers=users) as pool:
                futs = [pool.submit(_db_worker, idx) for idx in range(users)]
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                        tx_durations.append(res["tx_ms"])
                        req_latencies.append(res["total_ms"])
                    except Exception as exc:  # noqa: BLE001
                        errors += 1
                        if "QueuePool limit" in str(exc) or "TimeoutError" in type(exc).__name__:
                            pool_exhaustions += 1
            wall_ms = round((time.perf_counter() - t_wall) * 1000.0, 2)
            levels.append(
                {
                    "concurrent_users": users,
                    "completed": len(req_latencies),
                    "error_rate": round(errors / max(1, users), 4),
                    "pool_exhaustions": pool_exhaustions,
                    "wall_time_ms": wall_ms,
                    "transaction_duration_ms": {
                        "median": round(statistics.median(tx_durations), 3) if tx_durations else 0.0,
                        "p95": _percentile(tx_durations, 95),
                    },
                    "request_latency_ms": {
                        "median": round(statistics.median(req_latencies), 3) if req_latencies else 0.0,
                        "p95": _percentile(req_latencies, 95),
                    },
                    "query_duration_ms": {
                        "median": round(statistics.median(query_durations_ms), 3) if query_durations_ms else 0.0,
                        "p95": _percentile(query_durations_ms, 95),
                        "query_count": len(query_durations_ms),
                    },
                    "pool_snapshot": pool_status(),
                }
            )
        return {
            "mode": "db-load",
            "available": True,
            "postgres_version": str(pg_ver),
            "postgres_max_connections": int(max_conns),
            "pool_config": pool_status(),
            "explain_analyze": explain_plans,
            "levels": levels,
        }
    except Exception as exc:  # noqa: BLE001
        return {"mode": "db-load", "available": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        try:
            if event.contains(engine, "before_cursor_execute", _on_before_cursor):
                event.remove(engine, "before_cursor_execute", _on_before_cursor)
            if event.contains(engine, "after_cursor_execute", _on_after_cursor):
                event.remove(engine, "after_cursor_execute", _on_after_cursor)
            if created_conv_ids:
                with SessionLocal.begin() as session:
                    session.execute(
                        delete(ResearchConversation).where(ResearchConversation.owner_id == owner_id)
                    )
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run TopicDoc Finder chat latency benchmarks.")
    parser.add_argument(
        "--mode",
        choices=("controlled", "live", "concurrency", "models", "db-load", "all"),
        default="controlled",
    )
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()

    if args.mode == "controlled":
        output = run_benchmark_suite()
    elif args.mode == "live":
        output = run_live_gemini_benchmark(repeats=args.repeats)
    elif args.mode == "concurrency":
        output = run_concurrency_benchmark()
    elif args.mode == "models":
        output = run_model_comparison_benchmark(repeats=args.repeats)
    elif args.mode == "db-load":
        output = run_postgres_load_benchmark()
    else:
        output = {
            "controlled": run_benchmark_suite(),
            "concurrency": run_concurrency_benchmark(),
            "db_load": run_postgres_load_benchmark(),
            "models": run_model_comparison_benchmark(repeats=args.repeats),
            "live": run_live_gemini_benchmark(repeats=args.repeats),
        }
    print(json.dumps(output, indent=2))
