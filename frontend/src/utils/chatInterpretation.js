// How the research chat understood a question (backend conversation/turn_planner.py).

// What the server actually searched for this question. A follow-up such as
// "only after 2020" is searched as the full topic, so highlights and
// summaries follow the searched query, not the raw message.
export function searchedFor(turn) {
  const interpretation = turn?.interpretation
  const usesQuery = interpretation?.kind === 'search' || interpretation?.kind === 'papers'
  return usesQuery && interpretation.query ? interpretation.query : turn?.query || ''
}

// The name offered for a project started from the papers picked in a chat:
// the topic of its latest search that found papers.
export function projectNameSuggestion(turns = []) {
  const turn = [...turns].reverse().find((item) => item?.results?.length && item.interpretation?.kind !== 'papers')
  const topic = turn ? String(searchedFor(turn) || '').trim().slice(0, 120) : ''
  return topic ? topic.charAt(0).toUpperCase() + topic.slice(1) : ''
}

// The number a paper card shows: its number from the answer it was first
// shown in (a follow-up such as "compare #1 and #3" keeps #1 and #3), else
// its position.
export function cardNumber(paper, index) {
  return Number.isInteger(paper?.card_number) ? paper.card_number : index + 1
}

// "papers #1 and #3" / "paper #2" / "the papers shown earlier".
export function describePaperRefs(numbers) {
  const list = (numbers || []).map((n) => `#${n}`)
  if (!list.length) return 'the papers shown earlier'
  if (list.length === 1) return `paper ${list[0]}`
  return `papers ${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`
}

// "2018–2021 · arXiv" for the filters a question asked for ('' for none).
export function describeFilters(filters) {
  if (!filters) return ''
  const { year_from: from, year_to: to, sources } = filters
  const parts = []
  if (from && to) parts.push(from === to ? `${from}` : `${from}–${to}`)
  else if (from) parts.push(`${from} onwards`)
  else if (to) parts.push(`up to ${to}`)
  if (sources?.length) parts.push(sources.join(', '))
  return parts.join(' · ')
}
