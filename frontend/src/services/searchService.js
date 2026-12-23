import API_BASE_URL from "./api"
import { authFetch } from './http'

export async function searchKnowledgeBase(query, options = {}) {
  const { includeSummaries = true, sessionId = null } = options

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
