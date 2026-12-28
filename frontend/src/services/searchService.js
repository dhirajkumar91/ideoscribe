import API_BASE_URL from "./api"
import { authFetch } from './http'
import { createSseParser } from '../utils/sse'
import { pdfFileName } from '../utils/handoff'

export async function searchKnowledgeBase(query, options = {}) {
  const { includeSummaries = true, sessionId = null, literal = false } = options

  // Signed-in searches are saved to the user's Recents;
  // the response then carries session_id and entry_id. Passing sessionId adds
  // the question to that existing chat instead of starting a new one.
  const response = await authFetch(`${API_BASE_URL}/api/search/`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      query,
      include_summaries: includeSummaries,
      session_id: sessionId || undefined,
      // true: search the exact words instead of reading them as a follow-up.
      literal: literal || undefined,
    }),
  })

  if (!response.ok) {
    // 409: the chat is full. Its message is written for the user.
    if (response.status === 409) {
      let detail = ''
      try {
        detail = (await response.json())?.detail || ''
      } catch {
        // fall through to the generic message
      }
      const error = new Error(detail || 'This chat is full. Start a new chat to keep researching.')
      error.code = 'session_full'
      throw error
    }
    // 429: a guest used up their hourly searches; the message says to sign in.
    if (response.status === 429) {
      let detail = ''
      try {
        detail = (await response.json())?.detail || ''
      } catch {
        // fall through to the generic message
      }
      const error = new Error(detail || 'Too many searches. Sign in to keep researching.')
      error.code = 'rate_limited'
      throw error
    }
    throw new Error(`Search failed: ${response.status}`)
  }

  return response.json()
}

export async function getDocumentSummary(query, documentId, entryId = null) {
  if (!documentId) {
    throw new Error('A valid document ID is required.')
  }

  const response = await authFetch(`${API_BASE_URL}/api/search/summary/`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    // entry_id stores the summary in the saved session as well.
    body: JSON.stringify({ query, document_id: documentId, entry_id: entryId || undefined }),
  })

  if (!response.ok) {
    // 429: today's AI allowance is used up; the message is for the user.
    if (response.status === 429) {
      const data = await response.json().catch(() => ({}))
      const error = new Error(data?.detail || "Today's AI allowance is used up. Please come back tomorrow.")
      error.code = 'ai_limit'
      throw error
    }
    throw new Error(`Document summary failed: ${response.status}`)
  }

  return response.json()
}

// Stream a written answer for a saved question (entryId) from the papers it
// found. onToken(text) receives the answer as it is written; resolves with
// the final answer ({ text, citations, follow_ups, status }). Rejects with
// error.code 'ai_limit' when today's AI allowance is used up, and with an
// AbortError when signal aborts.
export async function streamAnswer(entryId, { onToken, signal } = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/search/answer/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ entry_id: entryId }),
    signal,
  })

  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    const error = new Error(data?.detail || 'A written answer could not be produced right now.')
    if (response.status === 429) error.code = 'ai_limit'
    throw error
  }

  let final = null
  let failure = null
  const feed = createSseParser((name, data) => {
    if (name === 'token' && typeof data.text === 'string') onToken?.(data.text)
    else if (name === 'done') final = data.answer
    else if (name === 'error') failure = new Error(data.message || 'A written answer could not be produced right now.')
  })

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    feed(decoder.decode(value, { stream: true }))
  }
  feed(decoder.decode())

  if (failure) throw failure
  if (!final) throw new Error('The answer stopped before it finished.')
  return final
}

// A library paper's PDF as a File, to hand to "Find gaps" or a project.
export async function fetchLibraryPdf(paper, { signal } = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/search/documents/${encodeURIComponent(paper.document_id)}/pdf`, { signal })
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(data?.detail || 'This paper\'s PDF could not be loaded.')
  }
  const blob = await response.blob()
  return new File([blob], pdfFileName(response.headers.get('Content-Disposition'), paper), { type: 'application/pdf' })
}
