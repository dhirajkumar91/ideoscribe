"""Select the main API persistence adapter from environment configuration."""

import os
from pathlib import Path

from adapters.persistence.json_file import JSONFileRepository, default_storage_directory
from adapters.persistence.postgres_research import PostgresResearchRepository
from adapters.persistence.cached_research import build_cached_repository


def create_research_repository():
    backend = os.getenv("RESEARCH_REPOSITORY_BACKEND", "postgres").strip().lower()
    if backend == "postgres":
        return build_cached_repository(PostgresResearchRepository())
    if backend == "json":
        directory = Path(os.getenv("RESEARCH_JSON_STORAGE_DIR", str(default_storage_directory()))).expanduser()
        return build_cached_repository(JSONFileRepository(directory))
    raise ValueError("RESEARCH_REPOSITORY_BACKEND must be 'postgres' or 'json' for FastAPI")
