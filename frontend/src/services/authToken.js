// Where the session token lives in the browser. The token is opaque (the
// server keeps only its hash) and is revoked server-side on sign-out.
const TOKEN_KEY = 'ideoscribe-auth-token'
// The last account the server confirmed for that token, so the app can open
// at once on the next visit and re-check the session in the background. It is
// display data only: the server still checks every request.
const USER_KEY = 'ideoscribe-auth-user'
export const AUTH_EXPIRED_EVENT = 'ideoscribe:auth-expired'

let memoryToken = null

export function getToken() {
  if (memoryToken) return memoryToken
  try {
    memoryToken = window.localStorage.getItem(TOKEN_KEY)
  } catch {
    // Storage unavailable: the session lasts for this page load only.
  }
  return memoryToken
}

export function setToken(token) {
  memoryToken = token
  try {
    window.localStorage.setItem(TOKEN_KEY, token)
  } catch {
    // keep the in-memory copy
  }
}

export function clearToken() {
  memoryToken = null
  try {
    window.localStorage.removeItem(TOKEN_KEY)
    window.localStorage.removeItem(USER_KEY)
  } catch {
    // nothing stored
  }
}

export function getCachedUser() {
  try {
    const raw = window.localStorage.getItem(USER_KEY)
    const user = raw ? JSON.parse(raw) : null
    return user && typeof user === 'object' && user.id != null ? user : null
  } catch {
    return null
  }
}

export function setCachedUser(user) {
  try {
    if (user) window.localStorage.setItem(USER_KEY, JSON.stringify(user))
    else window.localStorage.removeItem(USER_KEY)
  } catch {
    // not cached: the next visit waits for the server
  }
}
