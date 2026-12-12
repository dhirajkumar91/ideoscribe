import { AUTH_EXPIRED_EVENT, clearToken, getToken } from './authToken'

// Drop-in replacement for fetch() for API calls: adds the bearer token and,
// when a signed-in request comes back 401 (expired, revoked or deactivated),
// signs the browser out so the app returns to the sign-in page.
export async function authFetch(url, options = {}) {
  const token = getToken()
  const headers = new Headers(options.headers || {})
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(url, { ...options, headers })

  if (response.status === 401 && token) {
    clearToken()
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
  }
  return response
}
