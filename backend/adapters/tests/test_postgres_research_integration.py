"""Opt-in PostgreSQL integration checks; records are removed in finally."""

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from adapters.persistence.postgres_research import PostgresResearchRepository
from adapters.persistence.cached_research import CachedAnalysisRepository, RedisResearchCache
from database.models import AnalysisReport
from database.session import SessionLocal
from research_core.schemas.common import AnalysisMetadata, ProviderMetadata
from research_core.schemas.comparison import ComparisonResult, ResearchGapResult
from research_core.schemas.paper_analysis import PaperAnalysisData, PaperAnalysisResult
from research_core.schemas.research_gap import ResearchGapConfig


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_RESEARCH_POSTGRES_INTEGRATION") != "1",
    reason="set RUN_RESEARCH_POSTGRES_INTEGRATION=1 to use the configured PostgreSQL database",
)


def _paper_payload(model: str, digest: str) -> dict:
    result = PaperAnalysisResult(
        metadata=AnalysisMetadata(analysis_id=None, provider=ProviderMetadata(provider="integration-test", model=model)),
        document_name="integration.pdf",
        source_metadata={"source_sha256": digest, "requested_model": model, "prompt_version": "paper-analysis-v1"},
        analysis=PaperAnalysisData(
            paper_title="Integration test paper", research_objectives=[], problem_statement="test",
            methodology=[], algorithms=[], datasets=[], evaluation_metrics=[], major_findings=[],
            limitations=[], unanswered_questions=[], future_research_directions=[], supporting_evidence=[],
        ),
    )
    return result.model_dump(mode="json")


def test_postgres_paper_gap_comparison_persistence_dedup_and_retrieval():
    repository = PostgresResearchRepository()
    model = f"integration-{uuid4()}"
    first = _paper_payload(model, hashlib.sha256(str(uuid4()).encode()).hexdigest())
    second = _paper_payload(model, hashlib.sha256(str(uuid4()).encode()).hexdigest())
    created_ids = []
    try:
        with repository.generation_lock(f"integration:{model}"):
            pass
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(lambda _: repository.save_paper_analysis(first), range(2)))
        created_ids.extend(ids)
        assert ids[0] == ids[1]
        first_id = ids[0]
        second_id = repository.save_paper_analysis(second)
        created_ids.append(second_id)
        restarted_repository = PostgresResearchRepository()
        assert restarted_repository.get_paper_analysis(first_id)["metadata"]["analysis_id"] == first_id
        assert restarted_repository.find_paper_analysis(first["source_metadata"]["source_sha256"], model=model, prompt_version="paper-analysis-v1") is not None

        class UnavailableRedis:
            def get(self, _key): raise OSError("cache unavailable")
            def set(self, *_args, **_kwargs): raise OSError("cache unavailable")
        cached_repository = CachedAnalysisRepository(repository, RedisResearchCache(UnavailableRedis()))
        with cached_repository.generation_lock(f"integration-cache-fallback:{model}"):
            pass
        assert cached_repository.find_paper_analysis(
            first["source_metadata"]["source_sha256"], model=model, prompt_version="paper-analysis-v1"
        ) is not None

        config = ResearchGapConfig().model_dump(mode="json")
        gap = ResearchGapResult(
            metadata=AnalysisMetadata(analysis_id=None, provider=ProviderMetadata(provider="integration-test", model=model)),
            configuration_applied=config,
            source_analysis_ids=[first_id],
            report={"research_domain": "integration", "analysis_scope": "single_paper", "potential_research_gaps": []},
        ).model_dump(mode="json")
        gap_id = repository.save_gap_analysis(gap)
        created_ids.append(gap_id)
        assert restarted_repository.get_gap_analysis(gap_id)["metadata"]["analysis_id"] == gap_id
        assert restarted_repository.find_gap_analysis([first_id], config, model=model, prompt_version="research-gap-v2") is not None

        comparison = ComparisonResult(
            metadata=AnalysisMetadata(analysis_id=None, provider=ProviderMetadata(provider="integration-test", model=model)),
            source_analysis_ids=[first_id, second_id],
            report={"overall_conclusion": "integration"},
        ).model_dump(mode="json")
        comparison_id = repository.save_comparison(comparison)
        created_ids.append(comparison_id)
        assert restarted_repository.get_comparison(comparison_id)["source_analysis_ids"] == [first_id, second_id]
        assert restarted_repository.find_comparison([first_id, second_id], model=model) is not None
        assert restarted_repository.analysis_exists(comparison_id)
    finally:
        with SessionLocal.begin() as session:
            session.query(AnalysisReport).filter(AnalysisReport.id.in_(set(created_ids))).delete(synchronize_session=False)
