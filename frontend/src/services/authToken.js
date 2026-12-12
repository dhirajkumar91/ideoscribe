// Where the session token lives in the browser. The token is opaque (the
// server keeps only its hash) and is revoked server-side on sign-out.
const TOKEN_KEY = 'ideoscribe-auth-token'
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
  } catch {
    // nothing stored
  }
}
