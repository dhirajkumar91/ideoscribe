import API_BASE_URL from './api'
import { errorMessage } from './authService'
import { authFetch } from './http'

// Admin-only user management.

export async function listUsers({ search = '', limit = 50, offset = 0 } = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (search.trim()) params.set('search', search.trim())
  const response = await authFetch(`${API_BASE_URL}/api/users/?${params}`)
  if (!response.ok) throw new Error(await errorMessage(response, 'Could not load users.'))
  return response.json()
}

/** changes: { role?: 'admin' | 'user', is_active?: boolean } */
export async function updateUser(userId, changes) {
  const response = await authFetch(`${API_BASE_URL}/api/users/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })
  if (!response.ok) throw new Error(await errorMessage(response, 'Could not update this user.'))
  return response.json()
}
