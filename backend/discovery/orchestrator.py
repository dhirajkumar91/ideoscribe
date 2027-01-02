from concurrent.futures import ThreadPoolExecutor

from discovery.deduplication import deduplicate_papers
from discovery.relevance import rank_and_filter_papers
from discovery.sources.registry import create_default_registry


DEFAULT_MAX_RESULTS_PER_SOURCE = 10
MAX_RESULTS_PER_SOURCE = 25


def effective_per_source_limit(max_results=None) -> int:
    """Resolve the per-source fetch limit sent to every source adapter.

    A caller/UI supplied value is respected (clamped to the supported
    1..25 range); when it is missing or unusable the default of 10 per
    source is used, giving six sources a candidate pool large enough
    to yield roughly 20-25 deduplicated, relevant results.
    """
    if max_results is None:
        return DEFAULT_MAX_RESULTS_PER_SOURCE

    try:
        requested = int(max_results)
    except (TypeError, ValueError):
        return DEFAULT_MAX_RESULTS_PER_SOURCE

    if requested < 1:
        return DEFAULT_MAX_RESULTS_PER_SOURCE

    return min(requested, MAX_RESULTS_PER_SOURCE)


class SearchOrchestrator:

    def __init__(self):
        self.registry = create_default_registry()

    def search(self, topic: str, max_results: int = DEFAULT_MAX_RESULTS_PER_SOURCE) -> dict:
        if not topic or not topic.strip():
            raise ValueError("Search topic cannot be empty.")

        fetch_limit = effective_per_source_limit(max_results)

        papers = []
        errors = {}

        adapters = list(self.registry.get_all())

        def run(adapter):
            try:
                return adapter.search(topic=topic, max_results=fetch_limit), None
            except Exception as e:
                return None, str(e)

        # The sources are searched at the same time (the slowest one sets the
        # time, not their sum: requests are cut off after about 40 seconds on
        # AppSail). Results keep the registry's source order.
        with ThreadPoolExecutor(max_workers=max(1, len(adapters))) as pool:
            outcomes = list(pool.map(run, adapters))

        for adapter, (source_results, error) in zip(adapters, outcomes):
            source_name = adapter.source_name
            if error is not None:
                errors[source_name] = error
                continue
            for paper in source_results or []:
                paper = dict(paper)
                paper["source_name"] = source_name
                papers.append(paper)

        unique_papers = deduplicate_papers(papers)

        ranked_papers = rank_and_filter_papers(unique_papers, topic)

        return {
            "papers": ranked_papers,
            "errors": errors
        }
