import API_BASE_URL from './api'

/** A shared chat by its public token: { title, shared_at, entries }. No sign-in needed. */
export async function getSharedChat(token) {
  const response = await fetch(`${API_BASE_URL}/api/shared/${encodeURIComponent(token)}`)
  if (response.status === 404) throw new Error("This shared chat doesn't exist or has been removed.")
  if (!response.ok) throw new Error(`Could not open this shared chat (${response.status}).`)
  return response.json()
}
