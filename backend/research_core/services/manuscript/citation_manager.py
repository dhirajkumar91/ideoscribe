"""Citation and Reference Management for Phase 9 Manuscripts (IEEE, APA 7, ACM, Chicago, Vancouver)."""

from __future__ import annotations

import re
from typing import Any

from research_core.services.manuscript.schemas import CitationStyle

_CITE_PATTERN = re.compile(r"\\cite\{([^}]+)\}|\[([A-Za-z0-9_.:-]+)\]")

_RESERVED_BRACKET_MARKERS = frozenset({
    "literature_reported",
    "derived_analysis",
    "execution_generated",
    "researcher_entered",
    "supporting",
    "contradicting",
    "potentially_solved",
    "neutral",
    "inconclusive",
    "verified",
    "unverified",
    "conflicting",
    "n.d.",
    "provisional",
})


def _make_citation_key(raw: dict[str, Any], idx: int) -> str:
    authors = raw.get("authors") or []
    first_author = str(authors[0]).split()[-1] if authors else ""
    first_author = re.sub(r"[^A-Za-z0-9]", "", first_author)
    year = ""
    if raw.get("published_date"):
        year = str(raw["published_date"])[:4]
    title = str(raw.get("title") or raw.get("filename") or f"paper{idx}")
    slug = re.sub(r"[^A-Za-z0-9]", "", title.split()[0] if title.split() else f"ref{idx}")[:12]
    base = f"{first_author or 'ref'}{year}{slug}".lower()
    return base[:60] or f"ref{idx}"


def _format_authors_apa(authors: list[str]) -> str:
    if not authors:
        return "[Missing author]"
    if len(authors) == 1:
        return authors[0]
    if len(authors) == 2:
        return f"{authors[0]}, & {authors[1]}"
    return ", ".join(authors[:-1]) + f", & {authors[-1]}"


def _format_authors_ieee(authors: list[str]) -> str:
    if not authors:
        return "[Missing author]"
    if len(authors) > 3:
        return f"{authors[0]} et al."
    return ", ".join(authors)


# Discovery sources are where a paper was found, not where it was published: never print them as a venue.
_DISCOVERY_SOURCES = {"openalex", "core", "crossref", "semantic_scholar", "semanticscholar", "semantic scholar",
                      "pubmed", "europepmc", "europe_pmc", "upload", "uploaded", "library", "manual", "unknown", "web"}


def clean_venue(meta: dict[str, Any]) -> str:
    venue = str(meta.get("venue") or meta.get("source_name") or "").strip()
    if venue.lower() in _DISCOVERY_SOURCES:
        return ""
    if venue.lower() == "arxiv":
        arxiv_id = str(meta.get("arxiv_id") or "").strip()
        return f"arXiv preprint arXiv:{arxiv_id}" if arxiv_id else "arXiv preprint"
    return venue


def format_citation_entry(
    *,
    meta: dict[str, Any],
    style: CitationStyle,
    number: int | None = None,
    doi: str | None = None,
    source_url: str | None = None,
) -> str:
    authors = [str(a).strip() for a in (meta.get("authors") or []) if str(a).strip()]
    title = str(meta.get("title") or meta.get("filename") or "[Missing title]").strip()
    year = str(meta.get("year") or (str(meta.get("published_date"))[:4] if meta.get("published_date") else "") or "[n.d.]")
    venue = clean_venue(meta)
    doi_part = f" doi:{doi}." if doi else ""
    url_part = f" {source_url}" if (not doi and source_url) else ""

    if style == "IEEE":
        prefix = f"[{number}] " if number is not None else ""
        venue_part = f", {venue}" if venue else ""
        return f"{prefix}{_format_authors_ieee(authors)}, \"{title}\"{venue_part}, {year}.{doi_part}{url_part}".strip()
    if style == "APA 7":
        venue_part = f" {venue}." if venue else ""
        doi_url = f" https://doi.org/{doi}" if doi else (f" {source_url}" if source_url else "")
        return f"{_format_authors_apa(authors)} ({year}). {title}.{venue_part}{doi_url}".strip()
    if style == "ACM":
        prefix = f"[{number}] " if number is not None else ""
        venue_part = f". {venue}" if venue else ""
        return f"{prefix}{', '.join(authors) or '[Missing author]'}. {year}. {title}{venue_part}.{doi_part}{url_part}".strip()
    if style == "Chicago":
        venue_part = f" {venue}" if venue else ""
        return f"{', '.join(authors) or '[Missing author]'}. \"{title}.\"{venue_part} ({year}).{doi_part}{url_part}".strip()
    # Vancouver
    prefix = f"{number}. " if number is not None else ""
    venue_part = f" {venue}." if venue else ""
    return f"{prefix}{', '.join(authors) or '[Missing author]'}. {title}.{venue_part} {year}.{doi_part}{url_part}".strip()


def extract_in_text_keys(text: str) -> list[str]:
    keys: list[str] = []
    for match in _CITE_PATTERN.finditer(text or ""):
        if match.group(1):
            for part in match.group(1).split(","):
                k = part.strip()
                if k:
                    keys.append(k)
        elif match.group(2):
            k = match.group(2).strip()
            low = k.lower()
            # Ignore pure numeric IEEE citations like [1], MISSING markers, and reserved provenance/date tags.
            if k and not k.isdigit() and not low.startswith("missing:") and low not in _RESERVED_BRACKET_MARKERS:
                keys.append(k)
    return keys


class CitationManagerService:
    """Manages verified paper citations, formatting, duplicates, and IEEE numbering."""

    def sync_from_evidence(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        raw_evidence: dict[str, Any],
        citation_style: CitationStyle,
        repo: Any,
    ) -> list[dict[str, Any]]:
        papers = raw_evidence.get("papers") or []
        seen_keys: set[str] = set()
        records: list[dict[str, Any]] = []

        existing_by_key: dict[str, dict[str, Any]] = {}
        if hasattr(repo, "list_citations"):
            for ec in repo.list_citations(owner_id, manuscript_id) or []:
                existing_by_key[ec["citation_key"]] = ec

        for idx, p in enumerate(papers, start=1):
            key = _make_citation_key(p, idx)
            while key in seen_keys:
                key = f"{key}_{idx}"
            seen_keys.add(key)

            existing = existing_by_key.get(key) or {}
            ex_meta = existing.get("bibliographic_metadata") or {}
            # Preserve researcher-entered bibliographic fields across evidence refreshes.
            eff_title = p.get("title") or ex_meta.get("title") or p.get("filename")
            eff_authors = list(p.get("authors") or ex_meta.get("authors") or [])
            eff_pub_date = p.get("published_date") or ex_meta.get("published_date")
            eff_year = (str(eff_pub_date)[:4] if eff_pub_date else None) or ex_meta.get("year")
            eff_venue = p.get("source_name") or ex_meta.get("venue")
            eff_doi = p.get("doi") or existing.get("doi")
            eff_url = p.get("source_url") or existing.get("source_url")

            missing: list[str] = []
            if not eff_authors:
                missing.append("authors")
            if not eff_title:
                missing.append("title")
            if not eff_year:
                missing.append("year")
            if not eff_venue:
                missing.append("venue")
            if not eff_doi:
                missing.append("doi")

            meta = {
                "title": eff_title,
                "authors": eff_authors,
                "published_date": eff_pub_date,
                "year": eff_year,
                "venue": eff_venue,
                "external_id": p.get("external_id"),
                "analysis_report_id": p.get("analysis_report_id"),
                "title_source": p.get("title_source") or ex_meta.get("title_source"),
            }
            if missing and not eff_title:
                ver_status = "incomplete_metadata"
            elif p.get("analysis_report_id") and not missing:
                ver_status = "content_inspected"
            elif missing:
                ver_status = "incomplete_metadata"
            else:
                ver_status = "metadata_exists"

            records.append(
                {
                    "paper_id": p["id"],
                    "citation_key": key,
                    "citation_style": citation_style,
                    "bibliographic_metadata": meta,
                    "source_url": eff_url,
                    "doi": eff_doi,
                    "verification_status": ver_status,
                    "reference_number": idx,
                    "missing_fields": missing,
                    "formatted_reference": format_citation_entry(
                        meta=meta,
                        style=citation_style,
                        number=idx,
                        doi=eff_doi,
                        source_url=eff_url,
                    ),
                }
            )
        return repo.upsert_citations(owner_id, manuscript_id, records, replace_all=False)

    def validate_citations(
        self,
        *,
        owner_id: str,
        manuscript: dict[str, Any],
        sections: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        citation_style: CitationStyle | None,
        renumber_ieee: bool,
        verified_dois: dict[str, bool],
        inspected_paper_ids: list[str],
        repo: Any,
    ) -> dict[str, Any]:
        style: CitationStyle = citation_style or manuscript.get("citation_style") or "IEEE"
        by_key = {c["citation_key"]: dict(c) for c in citations}

        cited_keys_in_order: list[str] = []
        unresolved_keys: list[str] = []
        for sec in sections:
            for k in extract_in_text_keys(sec.get("content") or ""):
                if k in by_key:
                    if k not in cited_keys_in_order:
                        cited_keys_in_order.append(k)
                elif k not in unresolved_keys:
                    unresolved_keys.append(k)
            for ref_k in sec.get("citation_references") or []:
                if ref_k in by_key:
                    if ref_k not in cited_keys_in_order:
                        cited_keys_in_order.append(ref_k)
                elif ref_k not in unresolved_keys:
                    unresolved_keys.append(ref_k)

        uncited_keys = [c["citation_key"] for c in citations if c["citation_key"] not in cited_keys_in_order]

        # Duplicate detection by normalized DOI or normalized title
        seen_doi: dict[str, str] = {}
        seen_title: dict[str, str] = {}
        duplicates: list[dict[str, Any]] = []
        for c in citations:
            doi = str(c.get("doi") or "").strip().lower()
            title = str((c.get("bibliographic_metadata") or {}).get("title") or "").strip().lower()
            if doi:
                if doi in seen_doi:
                    duplicates.append({"reason": "duplicate_doi", "keys": [seen_doi[doi], c["citation_key"]], "value": doi})
                else:
                    seen_doi[doi] = c["citation_key"]
            if title:
                if title in seen_title:
                    duplicates.append({"reason": "duplicate_title", "keys": [seen_title[title], c["citation_key"]], "value": title})
                else:
                    seen_title[title] = c["citation_key"]

        # IEEE renumbering in order of first appearance (followed by uncited entries)
        ordered_keys = (
            cited_keys_in_order + uncited_keys
            if (renumber_ieee and style == "IEEE")
            else list(by_key.keys())
        )
        inspected_set = set(inspected_paper_ids or [])
        updated_records: list[dict[str, Any]] = []
        for num, key in enumerate(ordered_keys, start=1):
            c = dict(by_key[key])
            meta = c.get("bibliographic_metadata") or {}
            doi = c.get("doi")
            ver = c.get("verification_status") or "metadata_exists"
            if doi and verified_dois.get(str(doi)) is True and ver not in {"content_inspected", "claim_supported"}:
                ver = "doi_verified"
            if c.get("paper_id") and c["paper_id"] in inspected_set and ver != "claim_supported":
                ver = "content_inspected"
            c["citation_style"] = style
            c["reference_number"] = num
            c["verification_status"] = ver
            c["formatted_reference"] = format_citation_entry(
                meta=meta,
                style=style,
                number=num,
                doi=doi,
                source_url=c.get("source_url"),
            )
            updated_records.append(c)

        saved = repo.upsert_citations(owner_id, manuscript["id"], updated_records, replace_all=False)
        missing_metadata_warnings = [
            {"citation_key": c["citation_key"], "missing_fields": c["missing_fields"]}
            for c in saved
            if c.get("missing_fields")
        ]
        return {
            "citation_style": style,
            "total_citations": len(saved),
            "cited_keys": cited_keys_in_order,
            "uncited_keys": uncited_keys,
            "unresolved_keys": unresolved_keys,
            "duplicates": duplicates,
            "missing_metadata_warnings": missing_metadata_warnings,
            "citations": saved,
        }
