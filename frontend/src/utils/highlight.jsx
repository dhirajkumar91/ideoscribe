const STOP_WORDS = new Set([
  'the', 'and', 'for', 'with', 'from', 'into', 'about', 'what', 'which', 'how',
  'are', 'was', 'were', 'does', 'did', 'has', 'have', 'that', 'this', 'these',
  'those', 'their', 'its', 'can', 'not', 'but', 'any', 'all', 'via', 'using',
  // Two-letter words: as prefixes they would mark "In" inside "India".
  'in', 'of', 'on', 'to', 'at', 'by', 'is', 'an', 'as', 'or', 'be', 'it', 'we', 'vs',
])

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** Meaningful words of a query, used to highlight matches in results. */
export function getQueryTerms(query) {
  const words = String(query || '')
    .toLowerCase()
    .split(/[^\p{L}\p{N}-]+/u)
    .map((word) => word.replace(/^-+|-+$/g, ''))
    .filter((word) => word.length >= 2 && !STOP_WORDS.has(word))
  return [...new Set(words)]
}

/** Returns text with whole-word-prefix matches of terms wrapped in <mark>. */
export function highlightText(text, terms) {
  const value = String(text ?? '')
  if (!value || !terms?.length) return value

  const pattern = new RegExp(
    // Longest terms first, so "covid-19" wins over "covid".
    `(?<![\\p{L}\\p{N}])(${[...terms].sort((a, b) => b.length - a.length).map(escapeRegExp).join('|')})`,
    'giu',
  )
  const parts = value.split(pattern)
  if (parts.length === 1) return value

  return parts.map((part, index) =>
    index % 2 === 1 ? (
      <mark
        key={index}
        className="rounded-[3px] bg-slate-200 text-inherit [box-decoration-break:clone]"
      >
        {part}
      </mark>
    ) : (
      part
    ),
  )
}
