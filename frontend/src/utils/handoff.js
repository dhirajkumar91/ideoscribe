// Hands library papers from the research chat to another page ("Find gaps",
// a project) without a second download there. The files live only in memory
// for the next page that asks for them, and expire after a minute so a later
// visit never picks up an old handoff.

const MAX_AGE_MS = 60_000

let pending = null

export function handOffPapers(target, files, now = Date.now()) {
  pending = { target, files: [...files], at: now }
}

// The files handed to this page, if any. Read-only, so a component can call it
// from a state initializer (which React may run twice); clear it once used.
export function handedOffPapers(target, now = Date.now()) {
  if (!pending || pending.target !== target) return []
  if (now - pending.at > MAX_AGE_MS) {
    pending = null
    return []
  }
  return pending.files
}

export function clearHandedOffPapers(target) {
  if (pending?.target === target) pending = null
}

// The file name a library PDF is handed over with: from the server's
// Content-Disposition header, else the paper title.
export function pdfFileName(disposition, paper) {
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition || '')
  if (encoded) {
    try { return decodeURIComponent(encoded[1]) } catch { /* fall through */ }
  }
  const plain = /filename="([^"]+)"/i.exec(disposition || '')
  if (plain) return plain[1]
  const title = String(paper?.title || 'paper').replace(/[^\w\- ]+/g, '').trim().slice(0, 80) || 'paper'
  return `${title}.pdf`
}
