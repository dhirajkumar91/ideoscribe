import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import threading
import time

from adapters.persistence.cached_research import CachedAnalysisRepository, RedisResearchCache


class MemoryLock:
    def __init__(self, lock): self.lock = lock
    def acquire(self): return self.lock.acquire(timeout=120)
    def release(self): self.lock.release()


class MemoryRedis:
    def __init__(self): self.values = {}; self.locks = {}; self.guard = threading.Lock()
    def get(self, key): return self.values.get(key)
    def set(self, key, value, ex=None): self.values[key] = value
    def delete(self, key): self.values.pop(key, None)
    def lock(self, *args, **kwargs):
        key = args[0]
        with self.guard:
            if key not in self.locks:
                self.locks[key] = threading.Lock()
            return MemoryLock(self.locks[key])


class FakePostgresRepository:
    def __init__(self): self.lookups = 0; self.saved = None; self.value = None
    def find_paper_analysis(self, *args, **kwargs):
        self.lookups += 1
        return self.saved if self.saved is not None else self.value
    def find_gap_analysis(self, *args, **kwargs):
        self.lookups += 1
        return self.value
    def generation_lock(self, _identity):
        return _Lock()
    def save_paper_analysis(self, value):
        self.saved = value
        return "paper-id"
    def get_paper_analysis(self, _identifier): return self.saved


class _Lock:
    def __enter__(self): return self
    def __exit__(self, *_args): return False


def test_redis_read_through_cache_avoids_repeated_database_lookup():
    redis = MemoryRedis()
    postgres = FakePostgresRepository()
    postgres.value = {"metadata": {"analysis_id": "paper-id"}}
    repository = CachedAnalysisRepository(postgres, RedisResearchCache(redis, ttl_seconds=60))
    first = repository.find_paper_analysis("sha", model="gemini", prompt_version="v1")
    second = repository.find_paper_analysis("sha", model="gemini", prompt_version="v1")
    assert first == second == postgres.value
    assert postgres.lookups == 1
    assert len(redis.values) == 1


def test_redis_failure_falls_back_to_postgres():
    class UnavailableRedis:
        def get(self, _key): raise OSError("connection unavailable")
        def set(self, *_args, **_kwargs): raise OSError("connection unavailable")
    postgres = FakePostgresRepository()
    postgres.value = {"metadata": {"analysis_id": "paper-id"}}
    repository = CachedAnalysisRepository(postgres, RedisResearchCache(UnavailableRedis()))
    assert repository.find_paper_analysis("sha", model="gemini", prompt_version="v1") == postgres.value
    assert postgres.lookups == 1


def test_cache_keys_are_json_deterministic_and_do_not_contain_document_text():
    redis = MemoryRedis()
    postgres = FakePostgresRepository()
    postgres.value = {"metadata": {"analysis_id": "paper-id"}}
    repository = CachedAnalysisRepository(postgres, RedisResearchCache(redis))
    repository.find_gap_analysis(["b", "a"], {"z": 1, "a": 2}, model="m", prompt_version="v2")
    key, value = next(iter(redis.values.items()))
    assert "document" not in key
    assert json.loads(value) == {"metadata": {"analysis_id": "paper-id"}}


def test_repeated_identical_paper_analysis_uses_cache_without_second_provider_call(tmp_path):
    from research_core.providers.llm.base import LLMResponse
    from research_core.services.paper_analysis import PaperAnalysisService

    analysis = {
        "paper_title": "Cache test", "research_objectives": [], "problem_statement": "problem",
        "methodology": [], "algorithms": [], "datasets": [], "evaluation_metrics": [],
        "major_findings": [], "limitations": [], "unanswered_questions": [],
        "future_research_directions": [], "supporting_evidence": [],
    }

    class Provider:
        model = "cache-test-model"
        calls = 0
        def upload_document(self, _path): raise NotImplementedError
        def generate(self, *_args, **_kwargs):
            self.calls += 1
            time.sleep(0.03)
            return LLMResponse(json.dumps(analysis), self.model, "test")

    import fitz

    pdf = tmp_path / "paper.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Cache test research paper content.\n\n1. Introduction\nThis study validates caching.")
    doc.save(str(pdf))
    doc.close()
    raw_repo = FakePostgresRepository()
    repo = CachedAnalysisRepository(raw_repo, RedisResearchCache(MemoryRedis()))
    provider = Provider()
    service = PaperAnalysisService(provider, repository=repo)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _index: service.analyze(str(pdf)), range(2)))
    assert first.metadata.analysis_id == second.metadata.analysis_id == "paper-id"
    assert provider.calls == 1
