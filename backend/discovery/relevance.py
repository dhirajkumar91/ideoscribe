"""Relevance ranking and text cleanup for multi-source paper discovery.

Discovery aggregates papers from several external sources and merges
duplicates. Individual sources fill their ``results_per_source`` quota
with weakly related papers, so merged results are re-scored here against
the query, sorted by relevance, and stripped of clear off-topic
outliers. Filtering is tiered: strict survivors are returned first and,
when they are too few for a niche query, the highest-scoring remaining
candidates backfill the result instead of returning an empty set.

Scoring is deliberately simple and transparent:

* title term overlap is weighted higher than abstract overlap,
* core domain terms (e.g. ``dysarthria``, ``multilingual``,
  ``severity``) carry more weight than generic task terms, with
  synonym expansion and a small consecutive-phrase bonus,
* the highest-weighted domain term(s) in the query act as anchors:
  papers missing every anchor are strict-tier outliers (e.g. pure
  text-NLP or acoustic-scene papers for a dysarthria query),
* agreement across multiple sources earns a small boost.
"""

from __future__ import annotations

import html
import math
import re

TITLE_WEIGHT = 3.0
ABSTRACT_WEIGHT = 1.0
MULTI_SOURCE_BOOST_PER_SOURCE = 0.25
MULTI_SOURCE_BOOST_MAX_SOURCES = 3
PHRASE_TITLE_BONUS = 0.5
PHRASE_ABSTRACT_BONUS = 0.15
PHRASE_BONUS_CAP = 1.0

# Tiered filtering: strict survivors come first; if fewer than this many
# survive (niche query), the best remaining matched candidates backfill
# up to this count rather than leaving the admin with a near-empty set.
BACKFILL_MINIMUM_COUNT = 10

# Rarity anchors, for any topic (the domain weights below only know a few
# words). A query term that only some of the candidates mention is what
# makes the query specific; a term most of them mention ("detection",
# "learning") is not. When a query has both kinds, a paper must mention at
# least one of the specific terms to pass the strict tier, so "detection"
# alone no longer qualifies a paper for "<disease> detection".
RARE_TERM_SHARE = 0.5

# Core domain terms carry extra weight. The highest-weighted term(s)
# present in a query become anchors a paper must match to survive
# strict filtering. Terms not listed here weight 1.0, so generic
# queries (e.g. "machine learning healthcare") behave as before.
_DOMAIN_TERM_WEIGHTS = {
    "dysarthria": 3.0,
    "multilingual": 2.0,
    "lingual": 2.0,
    "severity": 2.0,
    "detection": 1.5,
    "classification": 1.5,
}

# Domain synonym groups: a paper token matching any member counts as a
# hit for a query term in the same group (e.g. a "multilingual" paper
# matches the query term "lingual" from "cross-lingual").
_TERM_SYNONYM_GROUPS = (
    {"dysarthria", "dysarthric", "dysarthrophonia"},
    {"multilingual", "multilanguage", "crosslingual", "bilingual", "polyglot"},
    {"lingual", "multilingual", "crosslingual"},
    {"severity", "severe", "severities"},
    {"detection", "detecting", "detector", "detect"},
    {
        "classification", "classifier", "classifying",
        "categorization", "categorisation",
    },
)

# Mirrors of the lexical helpers in ``database.search_repository``. The
# canonical helpers are preferred when importable; these fallbacks keep
# discovery usable (and unit-testable) without a database environment.
_FALLBACK_STOP_WORDS = {
    "a", "across", "among", "an", "and", "are", "as", "at", "be", "been",
    "being", "between", "but", "by", "during", "for", "from", "had", "has",
    "have", "he", "her", "hers", "him", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "me", "my", "of", "on", "or", "our", "ours",
    "per", "she", "so", "than", "that", "the", "their", "theirs", "them",
    "then", "there", "these", "they", "this", "those", "to", "too",
    "toward", "towards", "us", "via", "was", "we", "were", "what", "when",
    "where", "which", "who", "why", "will", "with", "within", "without",
    "you", "your",
}

_FALLBACK_GENERIC_TERMS = {
    "analysis", "application", "applications", "approach", "approaches",
    "based", "data", "effect", "effects", "evaluation", "factor", "factors",
    "finding", "findings", "impact", "impacts", "influence", "influencing",
    "method", "methodology", "methods", "model", "models", "overview",
    "paper", "papers", "research", "result", "results", "review", "role",
    "study", "studies", "survey", "system", "systems", "using",
}

_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
# Stray paragraph fragments, including incomplete ones missing the ">".
_STRAY_P_FRAGMENT_RE = re.compile(
    r"<\/?\s*(?:jats\s*:\s*)?p\b[^>]*>?|<\/?\s*jats\s*:\s*p\b[^>]*>?",
    re.IGNORECASE,
)
_BARE_FRAGMENT_RE = re.compile(
    r"/?\s*jats\s*:\s*p\s*>?|/\s*p\s*>",
    re.IGNORECASE,
)


def _fallback_terms(query: str) -> list[str]:
    raw_terms = re.findall(r"[A-Za-z0-9]+", query.lower())
    terms = []
    seen = set()
    for term in raw_terms:
        if term not in _FALLBACK_STOP_WORDS and term not in seen:
            seen.add(term)
            terms.append(term)
    alphabetic = [
        term for term in terms
        if len(term) >= 2 and any(char.isalpha() for char in term)
    ]
    specific = [term for term in (alphabetic or terms)
                if term not in _FALLBACK_GENERIC_TERMS]
    return specific or alphabetic or terms


def extract_query_terms(query: str | None) -> list[str]:
    """Return the specific (non-generic) query terms used for scoring."""
    if not isinstance(query, str) or not query.strip():
        return []

    try:
        from database.search_repository import (
            extract_lexical_terms,
            partition_lexical_terms,
        )

        _, terms = extract_lexical_terms(query)
        specific_terms, _ = partition_lexical_terms(terms)
        return list(specific_terms)
    except Exception:
        return _fallback_terms(query)


def clean_abstract(text) -> str | None:
    """Strip HTML/JATS fragments (e.g. ``</p>``, ``</jats:p>``) from text."""
    if text is None:
        return None

    if not isinstance(text, str):
        text = str(text)

    cleaned = html.unescape(text)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _STRAY_P_FRAGMENT_RE.sub(" ", cleaned)
    cleaned = _BARE_FRAGMENT_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split())

    return cleaned or None


def _author_tokens(name: str) -> list[str]:
    return re.findall(r"\w+", name.lower(), flags=re.UNICODE)


def _tokens_compatible(smaller: set[str], larger: set[str]) -> bool:
    """Whether every token of *smaller* is accounted for in *larger*.

    A token is accounted for when it appears verbatim in the other set,
    is a single-letter initial of a token there ("J." for "James"), or
    is a full token represented there by its initial ("James" vs "J.").
    Extra tokens in *larger* (e.g. a middle name) are ignored.
    """
    if not any(
        len(token) >= 2 and token in larger for token in smaller
    ):
        return False

    for token in smaller:
        if token in larger:
            continue
        if len(token) == 1 and any(
            other.startswith(token) for other in larger
        ):
            continue
        if len(token) >= 2 and token[0] in larger:
            continue
        return False

    return True


def _is_author_variant(first: list[str], second: list[str]) -> bool:
    """Whether two tokenized author names plausibly name the same person.

    Matches exact token sets (including "Last, First" reordering) and
    abbreviated variants such as "J. Smith" vs. "John Smith", while
    keeping distinct people who merely share a surname separate.
    Compatibility is tried in both directions because an initial can
    make the abbreviated set the same size as the full-name set.
    """
    if not first or not second:
        return False

    first_set = set(first)
    second_set = set(second)

    if first_set == second_set:
        return True

    return _tokens_compatible(first_set, second_set) or _tokens_compatible(
        second_set, first_set
    )


def _author_informativeness(tokens: list[str]) -> tuple[int, int]:
    return (sum(len(token) for token in tokens), len(tokens))


def deduplicate_authors(authors) -> list[str]:
    """Deduplicate author names and variants, preserving first-seen order.

    When a later variant is more informative ("John Smith" after
    "J. Smith") it replaces the earlier entry in place.
    """
    if not authors:
        return []

    if isinstance(authors, str):
        authors = [authors]

    result: list[str] = []
    result_tokens: list[list[str]] = []

    for raw_author in authors:
        if not isinstance(raw_author, str):
            continue

        name = " ".join(raw_author.split()).strip(" ,;")
        if not name:
            continue

        tokens = _author_tokens(name)
        if not tokens:
            continue

        duplicate_index = None
        for index, existing_tokens in enumerate(result_tokens):
            if _is_author_variant(existing_tokens, tokens):
                duplicate_index = index
                break

        if duplicate_index is None:
            result.append(name)
            result_tokens.append(tokens)
        elif _author_informativeness(tokens) > _author_informativeness(
            result_tokens[duplicate_index]
        ):
            result[duplicate_index] = name
            result_tokens[duplicate_index] = tokens

    return result


def clean_paper_metadata(paper: dict) -> dict:
    """Return a copy of *paper* with cleaned abstract/title and authors."""
    cleaned = dict(paper)

    if "abstract" in cleaned:
        cleaned["abstract"] = clean_abstract(cleaned.get("abstract"))

    if cleaned.get("title") is not None:
        cleaned["title"] = clean_abstract(cleaned.get("title"))

    if "authors" in cleaned:
        cleaned["authors"] = deduplicate_authors(cleaned.get("authors"))

    return cleaned


def _tokenize(text) -> list[str]:
    if not text or not isinstance(text, str):
        return []
    return re.findall(r"[a-z0-9]+", text.lower())


def _term_matches(term: str, tokens: list[str], token_set: set[str]) -> bool:
    """Exact match with light stem tolerance (mirrors relevance gating)."""
    if term in token_set:
        return True

    if len(term) >= 5:
        stem = term[:-1] if len(term) >= 7 and term.endswith("s") else term
        if any(token.startswith(stem) for token in tokens):
            return True

    if len(term) >= 6:
        prefix = term[: len(term) - 2]
        if len(prefix) >= 5 and any(
            token.startswith(prefix) for token in tokens
        ):
            return True

    return False


def _synonyms_for(term: str) -> set[str]:
    synonyms = {term}
    for group in _TERM_SYNONYM_GROUPS:
        if term in group:
            synonyms.update(group)
    return synonyms


def domain_term_weight(term: str) -> float:
    """Weight of a query term; core domain terms outweigh generic ones."""
    if term in _DOMAIN_TERM_WEIGHTS:
        return _DOMAIN_TERM_WEIGHTS[term]

    group_weights = [
        _DOMAIN_TERM_WEIGHTS[synonym]
        for synonym in _synonyms_for(term)
        if synonym in _DOMAIN_TERM_WEIGHTS
    ]
    return max(group_weights) if group_weights else 1.0


def _term_hit_set(terms, tokens, token_set) -> set[str]:
    """Query terms hit by *tokens*, expanding domain synonyms."""
    return {
        term
        for term in terms
        if any(
            _term_matches(synonym, tokens, token_set)
            for synonym in _synonyms_for(term)
        )
    }


def _phrase_hit_count(terms, tokens, token_set) -> int:
    """How many consecutive query-term bigrams appear consecutively."""
    if len(terms) < 2 or len(tokens) < 2:
        return 0

    def token_matches(token, term):
        return any(
            _term_matches(synonym, [token], {token})
            for synonym in _synonyms_for(term)
        )

    hits = 0
    for index in range(len(terms) - 1):
        first, second = terms[index], terms[index + 1]
        for position in range(len(tokens) - 1):
            if token_matches(tokens[position], first) and token_matches(
                tokens[position + 1], second
            ):
                hits += 1
                break

    return hits


def _source_count(paper: dict) -> int:
    sources = paper.get("sources") or []
    if isinstance(sources, (list, tuple, set)):
        count = len({str(source) for source in sources if source})
    else:
        count = 0

    if count == 0 and paper.get("source_name"):
        count = 1

    return count


def compute_paper_relevance(paper: dict, query_terms: list[str], term_weights=None) -> dict:
    """Compute weighted query-term overlap and the relevance score.

    ``term_weights`` may override per-term weights (dict term -> float);
    by default core domain terms are weighted via
    :func:`domain_term_weight`.
    """
    terms = list(query_terms or [])
    total_terms = len(terms)

    if term_weights is None:
        weights = {term: domain_term_weight(term) for term in terms}
    elif isinstance(term_weights, dict):
        weights = {
            term: float(term_weights.get(term, domain_term_weight(term)))
            for term in terms
        }
    else:
        weights = {term: float(weight) for term, weight in zip(terms, term_weights)}

    total_weight = sum(weights.values())

    title_tokens = _tokenize(paper.get("title"))
    abstract_tokens = _tokenize(paper.get("abstract"))
    title_token_set = set(title_tokens)
    abstract_token_set = set(abstract_tokens)

    title_hits = _term_hit_set(terms, title_tokens, title_token_set)
    abstract_hits = _term_hit_set(terms, abstract_tokens, abstract_token_set)
    matched_terms = title_hits | abstract_hits

    title_weighted = sum(weights[term] for term in title_hits)
    abstract_weighted = sum(weights[term] for term in abstract_hits)

    weighted_title_coverage = (title_weighted / total_weight) if total_weight else 0.0
    weighted_abstract_coverage = (
        (abstract_weighted / total_weight) if total_weight else 0.0
    )

    phrase_title_hits = _phrase_hit_count(terms, title_tokens, title_token_set)
    phrase_abstract_hits = _phrase_hit_count(
        terms, abstract_tokens, abstract_token_set
    )
    phrase_bonus = min(
        PHRASE_BONUS_CAP,
        PHRASE_TITLE_BONUS * phrase_title_hits
        + PHRASE_ABSTRACT_BONUS * phrase_abstract_hits,
    )

    max_weight = max(weights.values()) if weights else 0.0
    # Anchors only exist for domain-flavoured queries; with all weights
    # at 1.0 every term would be an "anchor" and the rule must not fire.
    anchor_terms = (
        {term for term, weight in weights.items() if weight == max_weight}
        if max_weight >= 2.0
        else set()
    )
    core_terms = {term for term, weight in weights.items() if weight >= 2.0}

    source_count = _source_count(paper)
    extra_sources = max(0, min(source_count, MULTI_SOURCE_BOOST_MAX_SOURCES) - 1)
    multi_source_boost = MULTI_SOURCE_BOOST_PER_SOURCE * extra_sources

    if total_terms:
        score = (
            TITLE_WEIGHT * weighted_title_coverage
            + ABSTRACT_WEIGHT * weighted_abstract_coverage
            + phrase_bonus
            + multi_source_boost
        )
    else:
        score = multi_source_boost

    return {
        "score": score,
        "title_hits": title_hits,
        "abstract_hits": abstract_hits,
        "matched_terms": matched_terms,
        "total_terms": total_terms,
        "source_count": source_count,
        "multi_source_boost": multi_source_boost,
        "overlap": (len(matched_terms) / total_terms) if total_terms else 0.0,
        "weighted_title_coverage": weighted_title_coverage,
        "weighted_abstract_coverage": weighted_abstract_coverage,
        "phrase_title_hits": phrase_title_hits,
        "phrase_abstract_hits": phrase_abstract_hits,
        "phrase_bonus": phrase_bonus,
        "term_weights": weights,
        "core_terms": core_terms,
        "core_hits": matched_terms & core_terms,
        "anchor_terms": anchor_terms,
        "anchor_hits": matched_terms & anchor_terms,
    }


def compute_relevance_score(paper: dict, query) -> float:
    """Score *paper* against a query string or a precomputed term list."""
    terms = extract_query_terms(query) if isinstance(query, str) else list(query or [])
    return compute_paper_relevance(paper, terms)["score"]


def _term_document_counts(scored, terms) -> dict[str, int]:
    """How many candidate papers mention each query term (title or abstract)."""
    return {
        term: sum(1 for _, _, relevance in scored if term in relevance["matched_terms"])
        for term in terms
    }


def rarity_anchor_terms(document_counts: dict[str, int], total_papers: int) -> set[str]:
    """Query terms specific enough to require (see RARE_TERM_SHARE).

    Empty when every matched term is equally common or equally rare: then
    there is nothing to tell the specific terms from the generic ones.
    """
    if total_papers <= 0:
        return set()
    limit = RARE_TERM_SHARE * total_papers
    specific = {term for term, count in document_counts.items() if 0 < count <= limit}
    general = {term for term, count in document_counts.items() if count > limit}
    return specific if specific and general else set()


def missing_query_terms(papers: list[dict], query) -> list[str]:
    """Query terms that no candidate paper mentions: a misspelling, or a
    topic none of the sources has (the results then match the rest of the
    query only)."""
    terms = extract_query_terms(query) if isinstance(query, str) else list(query or [])
    if not papers or not terms:
        return []
    scored = [(index, paper, compute_paper_relevance(clean_paper_metadata(paper), terms))
              for index, paper in enumerate(papers)]
    counts = _term_document_counts(scored, terms)
    return [term for term in terms if counts[term] == 0]


def _is_clear_outlier(relevance: dict, rarity_anchors: set[str] | None = None) -> bool:
    """Whether *relevance* shows only trivial query-term overlap.

    For domain-flavoured queries a paper must also match at least one
    anchor term (the highest-weighted core domain term(s) in the
    query); papers matching only generic task terms such as
    "classification" while missing the domain anchor are strict-tier
    outliers even when their raw overlap looks moderate.
    """
    total_terms = relevance["total_terms"]
    if total_terms == 0:
        return False

    matched_terms = relevance["matched_terms"]
    if not matched_terms:
        return True

    if relevance.get("anchor_terms") and not relevance.get("anchor_hits"):
        return True

    if rarity_anchors and not (matched_terms & rarity_anchors):
        return True

    if total_terms == 1:
        return False

    if relevance["title_hits"]:
        return False

    if len(matched_terms) >= 2:
        return False

    if relevance["overlap"] >= 0.5:
        return False

    # Independent sources agreeing on a paper is itself a relevance signal.
    if relevance["source_count"] >= 2:
        return False

    return True


def is_clear_outlier(paper: dict, query) -> bool:
    terms = extract_query_terms(query) if isinstance(query, str) else list(query or [])
    return _is_clear_outlier(compute_paper_relevance(paper, terms))


def rank_and_filter_papers(papers: list[dict], query: str) -> list[dict]:
    """Clean, score, and rank papers with tiered relevance filtering.

    Tier 1 (strict): papers passing :func:`_is_clear_outlier`, including
    the domain-anchor rule. Tier 2 (backfill): papers that failed the
    strict tier but match at least one query term. Tier 3: papers with
    no query-term overlap at all.

    Strict survivors are returned first (score-sorted). If fewer than
    ``BACKFILL_MINIMUM_COUNT`` survive — a niche query — tier-2 papers
    backfill the result up to that count instead of dropping
    everything. Tier-3 papers are only returned when tiers 1-2 are
    empty, so a valid niche query never returns zero results while
    zero-overlap filler stays out whenever real matches exist.

    Extra ranking fields are not written onto the returned papers, so
    the existing discovery response schema is unchanged.
    """
    if not papers:
        return []

    terms = extract_query_terms(query) if isinstance(query, str) else list(query or [])

    scored = []
    for original_index, paper in enumerate(papers):
        cleaned = clean_paper_metadata(paper)
        relevance = compute_paper_relevance(cleaned, terms)
        scored.append((original_index, cleaned, relevance))

    scored.sort(key=lambda item: (-item[2]["score"], item[0]))

    # Domain anchors (the weights above) take precedence; other topics get
    # anchors from how rare each query term is among these candidates.
    has_domain_anchors = any(relevance["anchor_terms"] for _, _, relevance in scored)
    rarity_anchors = (
        set() if has_domain_anchors
        else rarity_anchor_terms(_term_document_counts(scored, terms), len(scored))
    )

    strict_papers = []
    backfill_papers = []

    for _, paper, relevance in scored:
        if not _is_clear_outlier(relevance, rarity_anchors):
            strict_papers.append((paper, relevance))
        elif relevance["matched_terms"]:
            backfill_papers.append(paper)

    # A paper that matches only a small part of a longer topic ("dysarthria"
    # alone in a paper on speech therapy exercises, for "dysarthria
    # detection using machine learning"; "neural networks" alone, for
    # "graph neural networks for drug discovery") is only kept while too
    # few papers match more of it.
    if len(terms) >= 2:
        needed_terms = max(2, math.ceil(len(terms) / 2))
        fuller = [paper for paper, relevance in strict_papers if len(relevance["matched_terms"]) >= needed_terms]
        thin = [paper for paper, relevance in strict_papers if len(relevance["matched_terms"]) < needed_terms]
        if len(fuller) >= BACKFILL_MINIMUM_COUNT:
            strict_papers, backfill_papers = fuller, thin + backfill_papers
        else:
            strict_papers = fuller + thin
    else:
        strict_papers = [paper for paper, _ in strict_papers]

    results = list(strict_papers)

    if len(results) < BACKFILL_MINIMUM_COUNT:
        needed = BACKFILL_MINIMUM_COUNT - len(results)
        results.extend(backfill_papers[:needed])

    if results:
        return results

    return [paper for _, paper, _ in scored]
