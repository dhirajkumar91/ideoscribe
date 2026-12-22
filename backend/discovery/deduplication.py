import re
from urllib.parse import urlparse


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None

    doi = doi.strip().lower()

    doi = re.sub(
        r"^(https?://(dx\.)?doi\.org/|doi:\s*)",
        "",
        doi
    )

    return doi.strip()


def normalize_url(url: str | None) -> str | None:
    """Canonicalize a URL for duplicate detection across sources."""
    if not url or not isinstance(url, str):
        return None

    parsed = urlparse(url.strip())

    if parsed.netloc:
        normalized = f"{parsed.netloc.lower()}{parsed.path.lower()}"
    else:
        normalized = parsed.path.lower()

    if normalized.startswith("www."):
        normalized = normalized[4:]

    normalized = normalized.rstrip("/")

    return normalized or None


def _paper_urls(paper: dict) -> set[str]:
    urls = {
        normalize_url(paper.get("source_url")),
        normalize_url(paper.get("pdf_url")),
    }
    urls.discard(None)
    return urls


def normalize_title(title: str | None) -> str:
    if not title:
        return ""

    title = title.lower().strip()
    title = re.sub(r"[^\w\s]", "", title)
    title = re.sub(r"\s+", " ", title)

    return title


def merge_paper_metadata(existing: dict, incoming: dict) -> dict:
    merged = existing.copy()

    for key, value in incoming.items():

        if key == "source_name":
            continue

        if key == "sources":
            merged.setdefault("sources", [])
            for source in value or []:
                if source not in merged["sources"]:
                    merged["sources"].append(source)
            continue

        if key == "authors":
            if not merged.get("authors"):
                merged["authors"] = []
            incoming_authors = value or []
            if isinstance(incoming_authors, str):
                incoming_authors = [incoming_authors]
            for author in incoming_authors:
                if author not in merged["authors"]:
                    merged["authors"].append(author)
            continue

        if value is None or value == "":
            continue

        if key not in merged or merged[key] is None or merged[key] == "":
            merged[key] = value

    existing_sources = existing.get("sources", [])

    if existing.get("source_name"):
        existing_sources = existing_sources + [existing["source_name"]]

    incoming_sources = incoming.get("sources", [])

    if incoming.get("source_name"):
        incoming_sources = incoming_sources + [incoming["source_name"]]

    merged["sources"] = list(
        dict.fromkeys(existing_sources + incoming_sources)
    )

    merged.pop("source_name", None)

    return merged


def deduplicate_papers(papers: list[dict]) -> list[dict]:
    unique_papers = []
    doi_index = {}
    title_index = {}
    url_index = {}

    def dois_conflict(first_doi, second_doi):
        return bool(first_doi and second_doi and first_doi != second_doi)

    def register_indexes(index, paper):
        normalized_doi = normalize_doi(paper.get("doi"))
        if normalized_doi:
            doi_index[normalized_doi] = index

        normalized_title = normalize_title(paper.get("title"))
        if normalized_title:
            titles = title_index.setdefault(normalized_title, [])
            if index not in titles:
                titles.append(index)

        for url in _paper_urls(paper):
            url_index[url] = index

    for paper in papers:
        paper = dict(paper)

        normalized_doi = normalize_doi(paper.get("doi"))
        normalized_title = normalize_title(paper.get("title"))
        paper_urls = _paper_urls(paper)

        duplicate_index = None

        # Stage 1: DOI matching
        if normalized_doi and normalized_doi in doi_index:
            duplicate_index = doi_index[normalized_doi]

        # Stage 2: Compatible title matching
        elif normalized_title and normalized_title in title_index:
            for candidate_index in title_index[normalized_title]:
                existing = unique_papers[candidate_index]
                existing_doi = normalize_doi(existing.get("doi"))

                # Do not merge papers with conflicting DOIs
                if dois_conflict(normalized_doi, existing_doi):
                    continue

                duplicate_index = candidate_index
                break

        # Stage 3: Source/PDF URL matching (same landing page or PDF
        # reported by two sources under different titles/DOIs formats)
        if duplicate_index is None and paper_urls:
            for url in sorted(paper_urls):
                if url not in url_index:
                    continue

                candidate_index = url_index[url]
                existing = unique_papers[candidate_index]
                existing_doi = normalize_doi(existing.get("doi"))

                if dois_conflict(normalized_doi, existing_doi):
                    continue

                duplicate_index = candidate_index
                break

        if duplicate_index is not None:
            existing = unique_papers[duplicate_index]

            merged = merge_paper_metadata(existing, paper)

            unique_papers[duplicate_index] = merged

            register_indexes(duplicate_index, merged)

        else:
            paper["sources"] = list(
                dict.fromkeys(
                    paper.get("sources", [])
                    + ([paper["source_name"]] if paper.get("source_name") else [])
                )
            )

            paper.pop("source_name", None)

            index = len(unique_papers)
            unique_papers.append(paper)

            register_indexes(index, paper)

    return unique_papers