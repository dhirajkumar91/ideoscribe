from discovery.sources.openalex import OpenAlexAdapter
from discovery.sources.crossref import CrossrefAdapter
from discovery.sources.arxiv import ArxivAdapter
from discovery.sources.pubmed import PubMedAdapter
from discovery.sources.semantic_scholar import SemanticScholarAdapter
from discovery.sources.core import CoreAdapter

from discovery.sources.base import BaseSourceAdapter


class SourceRegistry:

    def __init__(self):
        self._adapters: dict[str, BaseSourceAdapter] = {}

    def register(self, adapter: BaseSourceAdapter) -> None:
        source_name = adapter.source_name.lower().strip()

        if source_name in self._adapters:
            raise ValueError(f"Source '{source_name}' is already registered.")

        self._adapters[source_name] = adapter

    def get(self, source_name: str) -> BaseSourceAdapter:
        source_name = source_name.lower().strip()

        if source_name not in self._adapters:
            raise ValueError(f"Source '{source_name}' is not registered.")

        return self._adapters[source_name]

    def get_all(self) -> list[BaseSourceAdapter]:
        return list(self._adapters.values())

    def get_source_names(self) -> list[str]:
        return list(self._adapters.keys())

    def __len__(self) -> int:
        return len(self._adapters)
    

def create_default_registry() -> SourceRegistry:
    registry = SourceRegistry()

    adapters = [
        OpenAlexAdapter(),
        CrossrefAdapter(),
        ArxivAdapter(),
        PubMedAdapter(),
        SemanticScholarAdapter(),
        CoreAdapter(),
    ]

    for adapter in adapters:
        registry.register(adapter)

    return registry