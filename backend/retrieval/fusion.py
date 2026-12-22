"""
Rank fusion and per-document diversification of retrieval candidates.

* :func:`reciprocal_rank_fusion` merges a semantic (pgvector) ranking and a
  lexical (PostgreSQL full-text) ranking by position, since cosine
  similarity and ts_rank scores are on different scales.
* ``diversify_*_by_document`` picks high-ranked items round-robin across
  documents so one paper cannot dominate the candidate pool.
"""


RRF_K = 60


def reciprocal_rank_fusion(
    semantic_results,
    lexical_results,
    limit=50,
    rrf_k=RRF_K,
    id_field="chunk_id",
):
    """
    Combine semantic and lexical results using Reciprocal Rank Fusion.

    RRF uses result positions rather than adding cosine similarity and
    PostgreSQL ts_rank scores, because those scores have different scales.

    Each result keeps its original metadata and scores. The fused ranking
    is exposed separately as:
        - hybrid_score
        - semantic_rank
        - lexical_rank
        - hybrid_rank

    `similarity_score` remains the original cosine-derived value when
    available. It is not overwritten with the RRF score.
    """

    if limit <= 0:
        raise ValueError("Fusion limit must be greater than 0.")

    if rrf_k < 0:
        raise ValueError("RRF constant cannot be negative.")

    fused = {}

    def add_ranked_results(results, rank_field):
        for rank, result in enumerate(results, start=1):
            # UUID values are returned by SQLAlchemy for item IDs.
            # String conversion makes IDs robust across repository adapters.
            item_id = result.get(id_field)
            if item_id is None:
                continue

            key = str(item_id)

            if key not in fused:
                fused[key] = {
                    **result,
                    "hybrid_score": 0.0,
                    "semantic_rank": None,
                    "lexical_rank": None,
                }

            item = fused[key]
            item[rank_field] = rank
            item["hybrid_score"] += 1.0 / (rrf_k + rank)

            # Prefer non-null metadata and preserve the semantic similarity
            # if the same item appears in both result lists.
            for field, value in result.items():
                if item.get(field) is None and value is not None:
                    item[field] = value

    add_ranked_results(semantic_results, "semantic_rank")
    add_ranked_results(lexical_results, "lexical_rank")

    ranked_results = sorted(
        fused.values(),
        key=lambda item: item["hybrid_score"],
        reverse=True,
    )

    # Normalize the RRF score to a convenient 0..1 range. This is a
    # ranking score, NOT a probability or cosine similarity.
    maximum_possible_score = 2.0 / (rrf_k + 1)

    for hybrid_rank, item in enumerate(ranked_results[:limit], start=1):
        item["hybrid_rank"] = hybrid_rank
        item["relevance_score"] = min(
            item["hybrid_score"] / maximum_possible_score,
            1.0,
        )

    return ranked_results[:limit]


def diversify_items_by_document(
    items,
    limit=50,
    max_per_document=3,
):
    """
    Select high-ranked items round-robin across documents while preventing one
    document from dominating the candidate pool.
    """

    if not items or limit <= 0 or max_per_document <= 0:
        return []

    document_buckets = {}

    for index, item in enumerate(items):
        document_id = item.get("document_id")

        bucket_key = (
            ("document", str(document_id))
            if document_id is not None
            else ("unknown", index)
        )

        document_buckets.setdefault(bucket_key, []).append(item)

    diversified = []
    round_index = 0

    while len(diversified) < limit:
        added_in_round = False

        for document_items in document_buckets.values():
            if round_index < min(
                len(document_items),
                max_per_document,
            ):
                diversified.append(document_items[round_index])
                added_in_round = True

                if len(diversified) >= limit:
                    break

        if not added_in_round:
            break

        round_index += 1

    return diversified


def diversify_chunks_by_document(
    chunks,
    limit=50,
    max_per_document=3,
):
    """Select high-ranked chunks across documents while capping per-document count."""
    return diversify_items_by_document(
        items=chunks,
        limit=limit,
        max_per_document=max_per_document,
    )


def diversify_figures_by_document(
    figures,
    limit=50,
    max_per_document=3,
):
    """Select high-ranked figures across documents while capping per-document count."""
    return diversify_items_by_document(
        items=figures,
        limit=limit,
        max_per_document=max_per_document,
    )


def diversify_tables_by_document(
    tables,
    limit=50,
    max_per_document=3,
):
    """Select high-ranked tables across documents while capping per-document count."""
    return diversify_items_by_document(
        items=tables,
        limit=limit,
        max_per_document=max_per_document,
    )
