"""
Batch embedding of extracted content (text chunks, tables, figures).

Records are embedded through the shared LangChain embeddings model
(:func:`embeddings.gemini.get_embeddings`). Each record is embedded together
with its heading (section, table or figure title), in as few requests as
possible. A failed request is retried with backoff; if every API key is out
of quota, the remaining records fail at once with that reason instead of
retrying for minutes.
"""

import time

from embeddings.gemini import (
    MAX_TEXTS_PER_REQUEST,
    EmbeddingQuotaExhausted,
    get_embeddings,
    plan_requests,
)


def embed_chunks(
    chunks,
    batch_size=MAX_TEXTS_PER_REQUEST,
    max_retries=2,
    retry_delay=2,
    progress_callback=None,
    embeddings=None,
):
    """
    Generate embeddings for document chunks.

    Each chunk needs ``chunk_index`` and ``content``; ``section_title`` is
    used as the embedding title when present.

    Each successful result retains its original chunk metadata, in the
    original order, plus an ``embedding``. Failed chunks are recorded
    separately.

    Optional progress_callback receives:
        completed_chunks
        total_chunks
        successful_chunks
        failed_chunks
        current_batch
        total_batches

    Returns:
        {"results": [...], "failures": [{"chunk_index", "error"}, ...]}
    """

    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero.")

    if max_retries < 0:
        raise ValueError("max_retries cannot be negative.")

    results = []
    failures = []

    total_chunks = len(chunks)
    completed_chunks = 0

    if total_chunks == 0:
        return {
            "results": results,
            "failures": failures,
        }

    if embeddings is None:
        embeddings = get_embeddings()

    # Empty chunks cannot be embedded: record them without a request.
    embeddable = []

    for position, chunk in enumerate(chunks):
        if chunk.get("content") and str(chunk["content"]).strip():
            embeddable.append(position)
        else:
            failures.append({
                "chunk_index": chunk["chunk_index"],
                "error": "Chunk text is empty.",
            })
            completed_chunks += 1

    # Requests: grouped by the model's size limits, then by batch_size.
    request_groups = []

    for group in plan_requests([
        f"{chunks[position].get('section_title') or ''} {chunks[position]['content']}"
        for position in embeddable
    ]):
        positions = [embeddable[index] for index in group]

        for start in range(0, len(positions), batch_size):
            request_groups.append(positions[start:start + batch_size])

    total_batches = len(request_groups)
    vectors_by_position = {}

    def report_progress(current_batch):
        """
        Report progress without interrupting embedding generation.
        """

        if progress_callback is None:
            return

        try:
            progress_callback({
                "completed_chunks": completed_chunks,
                "total_chunks": total_chunks,
                "successful_chunks": len(vectors_by_position),
                "failed_chunks": len(failures),
                "current_batch": current_batch,
                "total_batches": total_batches,
            })

        except Exception as error:
            print(f"Progress reporting failed: {error}")

    report_progress(0)

    quota_error = None

    for batch_number, positions in enumerate(request_groups, start=1):

        if quota_error is not None:
            # Every key is out: fail the rest at once with the same reason.
            for position in positions:
                failures.append({
                    "chunk_index": chunks[position]["chunk_index"],
                    "error": str(quota_error),
                })
            completed_chunks += len(positions)
            report_progress(batch_number)
            continue

        print(
            f"\nEmbedding request {batch_number}/{total_batches} "
            f"({len(positions)} chunks)"
        )

        for attempt in range(max_retries + 1):

            try:
                vectors = embeddings.embed_titled_documents([
                    (chunks[position]["content"], chunks[position].get("section_title"))
                    for position in positions
                ])

                for position, vector in zip(positions, vectors):
                    vectors_by_position[position] = vector

                print(f"  {len(positions)} embeddings generated")
                break

            except EmbeddingQuotaExhausted as error:
                print(f"  {error}")
                quota_error = error

                for position in positions:
                    failures.append({
                        "chunk_index": chunks[position]["chunk_index"],
                        "error": str(error),
                    })
                break

            except Exception as error:

                if attempt < max_retries:
                    delay = retry_delay * (2 ** attempt)
                    print(
                        f"  Request {batch_number} attempt {attempt + 1} "
                        f"failed: {error}. Retrying in {delay} seconds..."
                    )
                    time.sleep(delay)

                else:
                    print(
                        f"  Request {batch_number} failed after "
                        f"{max_retries + 1} attempts: {error}"
                    )

                    for position in positions:
                        failures.append({
                            "chunk_index": chunks[position]["chunk_index"],
                            "error": str(error),
                        })

        # A chunk is counted after it succeeds or exhausts retries.
        completed_chunks += len(positions)

        report_progress(batch_number)

    # Successful results, in the original chunk order.
    for position in sorted(vectors_by_position):
        results.append({
            **chunks[position],
            "embedding": vectors_by_position[position],
        })

    report_progress(total_batches)

    return {
        "results": results,
        "failures": failures,
    }


def embed_tables(
    tables,
    batch_size=MAX_TEXTS_PER_REQUEST,
    max_retries=2,
    retry_delay=2,
    progress_callback=None,
    embeddings=None,
):
    """
    Generate embeddings for extracted PDF tables.

    A table is embedded from its ``table_text`` under its table title (or
    section title). The original table metadata is preserved.

    Returns:
        {"results": [...], "failures": [{"table_index", "error"}, ...]}
    """

    if not tables:
        return {
            "results": [],
            "failures": [],
        }

    table_inputs = []

    for table in tables:
        table_index = table["table_index"]

        table_title = (
            table.get("table_title")
            or table.get("section_title")
            or "Untitled table"
        )

        table_inputs.append({
            **table,
            "_original_section_title": table.get("section_title"),
            "chunk_index": table_index,
            "content": table["table_text"],
            "section_title": table_title,
        })

    batch_result = embed_chunks(
        chunks=table_inputs,
        batch_size=batch_size,
        max_retries=max_retries,
        retry_delay=retry_delay,
        progress_callback=progress_callback,
        embeddings=embeddings,
    )

    # Remove temporary chunk-specific fields.
    results = []

    for result in batch_result["results"]:
        table_result = {
            key: value
            for key, value in result.items()
            if key not in (
                "chunk_index",
                "content",
                "_original_section_title",
            )
        }

        table_result["section_title"] = result["_original_section_title"]

        results.append(table_result)

    failures = [
        {
            "table_index": failure["chunk_index"],
            "error": failure["error"],
        }
        for failure in batch_result["failures"]
    ]

    return {
        "results": results,
        "failures": failures,
    }
