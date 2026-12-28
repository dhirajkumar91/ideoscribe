// Turns a written chat answer into blocks the page can render safely
// (no HTML): paragraphs and bullet lists, with **bold** and citation
// markers such as [2], [1, 3] or [2-4] (numbers refer to the paper cards).

const CITATION = /\[(\d{1,2}(?:\s*[,–-]\s*\d{1,2})*)\]/g
const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/

// [2-4] -> [2, 3, 4]; keeps order, drops duplicates and absurd ranges.
export function citationNumbers(inner) {
  const numbers = []
  for (const part of String(inner).split(/\s*,\s*/)) {
    const [lo, hi = lo] = part.split(/\s*[–-]\s*/).map((n) => Number.parseInt(n, 10))
    if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi < lo || hi - lo > 10) continue
    for (let n = lo; n <= hi; n += 1) if (!numbers.includes(n)) numbers.push(n)
  }
  return numbers
}

// Inline pieces of one line: text, bold text and citations.
export function parseInline(line) {
  const segments = []
  const pushText = (text, bold) => {
    if (!text) return
    let last = 0
    for (const match of text.matchAll(CITATION)) {
      if (match.index > last) segments.push({ type: bold ? 'bold' : 'text', text: text.slice(last, match.index) })
      const numbers = citationNumbers(match[1])
      if (numbers.length) segments.push({ type: 'cite', numbers })
      else segments.push({ type: bold ? 'bold' : 'text', text: match[0] })
      last = match.index + match[0].length
    }
    if (last < text.length) segments.push({ type: bold ? 'bold' : 'text', text: text.slice(last) })
  }
  const parts = String(line).split('**')
  // An unmatched ** (still streaming) stays as plain text.
  const balanced = parts.length % 2 === 1
  parts.forEach((part, index) => {
    if (!balanced && index === parts.length - 1 && index % 2 === 1) pushText(`**${part}`, false)
    else pushText(part, balanced && index % 2 === 1)
  })
  return segments
}

// Paragraph and list blocks of the whole answer.
export function parseAnswer(text) {
  const blocks = []
  let paragraph = []
  let list = null
  const flushParagraph = () => {
    if (paragraph.length) blocks.push({ type: 'paragraph', segments: parseInline(paragraph.join(' ')) })
    paragraph = []
  }
  const flushList = () => {
    if (list) blocks.push(list)
    list = null
  }
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trim()
    if (!line) {
      flushParagraph()
      flushList()
    } else if (BULLET.test(raw)) {
      flushParagraph()
      if (!list) list = { type: 'list', items: [] }
      list.items.push(parseInline(line.replace(BULLET, '')))
    } else if (list && /^\s{2,}/.test(raw)) {
      // An indented continuation of the previous bullet.
      list.items[list.items.length - 1].push({ type: 'text', text: ' ' }, ...parseInline(line))
    } else {
      flushList()
      paragraph.push(line.replace(/^#{1,6}\s+/, ''))
    }
  }
  flushParagraph()
  flushList()
  return blocks
}
