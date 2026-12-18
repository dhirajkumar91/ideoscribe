"""Select the main API persistence adapter from environment configuration."""

from adapters.persistence.json_file import JSONFileRepository
from adapters.persistence.postgres_research import PostgresResearchRepository
from adapters.persistence.cached_research import build_cached_repository
from research_core.config import PlatformSettings


def create_research_repository():
    storage = PlatformSettings.from_env().storage
    if storage.repository_backend == "postgres":
        return build_cached_repository(PostgresResearchRepository())
    if storage.repository_backend == "json":
        return build_cached_repository(JSONFileRepository(storage.json_storage_dir))
    raise ValueError("RESEARCH_REPOSITORY_BACKEND must be 'postgres' or 'json' for FastAPI")
