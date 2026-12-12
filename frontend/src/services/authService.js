import API_BASE_URL from './api'
import { authFetch } from './http'

// FastAPI returns `detail` as a string for our own errors and as a list for
// request validation errors; turn either into one readable sentence.
async function errorMessage(response, fallback) {
  try {
    const body = await response.json()
    if (typeof body?.detail === 'string') return body.detail
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg
  } catch {
    // not JSON
  }
  return fallback
}

async function post(path, payload, fallback) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  } catch {
    throw new Error('Cannot reach the server. Check that the backend is running.')
  }
  if (!response.ok) throw new Error(await errorMessage(response, fallback))
  return response.json()
}

/** Step 1 of sign-up: checks the details and emails a code (no account yet). */
export function register({ fullName, email, password }) {
  return post('/register', { full_name: fullName, email, password }, 'Could not create your account.')
}

/** Step 2 of sign-up: the emailed code creates the account: { access_token, user }. */
export function verifySignup({ email, code }) {
  return post('/register/verify', { email, code }, 'Could not confirm your email.')
}

/** "Continue with email": emails a sign-in code. */
export function requestEmailCode({ email }) {
  return post('/email-code', { email }, 'Could not send a code.')
}

/** { status: 'signed_in', access_token, user } or { status: 'needs_profile', signup_token } */
export function verifyEmailCode({ email, code }) {
  return post('/email-code/verify', { email, code }, 'Could not check the code.')
}

/** New email after a sign-in code: name and password finish the account. */
export function completeEmailSignup({ email, signupToken, fullName, password }) {
  return post(
    '/email-code/complete',
    { email, signup_token: signupToken, full_name: fullName, password },
    'Could not create your account.',
  )
}

export function requestPasswordReset({ email }) {
  return post('/password-reset', { email }, 'Could not send a reset code.')
}

/** Sets the new password and signs in: { access_token, user }. */
export function confirmPasswordReset({ email, code, newPassword }) {
  return post('/password-reset/confirm', { email, code, new_password: newPassword }, 'Could not reset your password.')
}

/** { access_token, user } */
export function login({ email, password }) {
  return post('/login', { email, password }, 'Could not sign you in.')
}

/** The signed-in user, or null when the token is missing, expired or revoked. */
export async function fetchCurrentUser() {
  const response = await authFetch(`${API_BASE_URL}/api/auth/me`)
  if (response.status === 401) return null
  if (!response.ok) throw new Error(`Could not load your account (${response.status}).`)
  return response.json()
}

/** Revokes the token on the server. Best effort: sign-out proceeds regardless. */
export async function logout() {
  try {
    await authFetch(`${API_BASE_URL}/api/auth/logout`, { method: 'POST' })
  } catch {
    // offline: the local token is still discarded
  }
}

export { errorMessage }

/** Changes the signed-in user's display name; returns the updated user. */
export async function updateProfile({ fullName }) {
  const response = await authFetch(`${API_BASE_URL}/api/auth/me`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ full_name: fullName }),
  })
  if (!response.ok) throw new Error(await errorMessage(response, 'Could not save your name.'))
  return response.json()
}

/** Other browsers are signed out; this one stays signed in. */
export async function changePassword({ currentPassword, newPassword }) {
  const response = await authFetch(`${API_BASE_URL}/api/auth/change-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  })
  if (!response.ok) throw new Error(await errorMessage(response, 'Could not change your password.'))
}

export async function logoutOtherSessions() {
  const response = await authFetch(`${API_BASE_URL}/api/auth/logout-others`, { method: 'POST' })
  if (!response.ok) throw new Error(await errorMessage(response, 'Could not sign out other devices.'))
}
