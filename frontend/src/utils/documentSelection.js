// Selection of pending documents for one processing batch: a list of document
// IDs, in the order they were picked, never longer than `max`.

export function toggleDocument(selected, id, max) {
  if (selected.includes(id)) return selected.filter((item) => item !== id);
  return selected.length < max ? [...selected, id] : selected;
}

// Header checkbox: unselect this page's documents if all of them (or as many
// as the limit allows) are selected, otherwise add them up to the limit.
export function togglePage(selected, pageIds, max) {
  const missing = pageIds.filter((id) => !selected.includes(id));
  if (missing.length === 0 || selected.length >= max) {
    return selected.filter((id) => !pageIds.includes(id));
  }
  return [...selected, ...missing].slice(0, max);
}

// Drop documents that are known to be no longer pending. Documents on other
// pages are not in `documents` and stay selected.
export function keepPending(selected, documents) {
  const stale = new Set(
    documents
      .filter((document) => document.processing_status !== "pending")
      .map((document) => document.document_id),
  );
  return selected.some((id) => stale.has(id)) ? selected.filter((id) => !stale.has(id)) : selected;
}
