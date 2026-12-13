import API_BASE_URL from './api'
import { authFetch } from './http'

async function request(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/activity${path}`, {
    ...options,
    headers: options.body ? { 'Content-Type': 'application/json' } : {},
  })

  if (!response.ok) {
    const error = new Error(
      response.status === 404 ? 'This research session no longer exists.' : `Request failed: ${response.status}`,
    )
    error.status = response.status
    throw error
  }

  return response.status === 204 ? null : response.json()
}

export function listActivity({ limit = 30, offset = 0, query = '', signal } = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (query.trim()) params.set('q', query.trim())
  return request(`/?${params}`, signal ? { signal } : {})
}

export function getActivity(sessionId) {
  return request(`/${encodeURIComponent(sessionId)}`)
}

export function updateActivity(sessionId, changes) {
  return request(`/${encodeURIComponent(sessionId)}`, {
    method: 'PATCH',
    body: JSON.stringify(changes),
  })
}

export function deleteActivity(sessionId) {
  return request(`/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
}

// ---- Sharing: a public, read-only link to a snapshot of a chat ----

/** { shared, link: { token, title, created_at, updated_at, question_count } | null } */
export function getShareStatus(sessionId) {
  return request(`/${encodeURIComponent(sessionId)}/share`)
}

/** Creates the link, or updates it to include newer questions. */
export function shareChat(sessionId) {
  return request(`/${encodeURIComponent(sessionId)}/share`, { method: 'POST' })
}

export function unshareChat(sessionId) {
  return request(`/${encodeURIComponent(sessionId)}/share`, { method: 'DELETE' })
}

export function shareUrl(token) {
  return `${window.location.origin}/share/${token}`
}
