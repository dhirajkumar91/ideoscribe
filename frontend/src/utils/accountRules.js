// Same rules as the server (backend/auth/security.py); the server re-checks.
export const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
export const PASSWORD_HINT = 'At least 8 characters, with a letter and a number.'

export function emailProblem(email) {
  return EMAIL_PATTERN.test(String(email || '').trim()) ? '' : 'Enter a valid email address.'
}

export function passwordProblem(password) {
  const value = String(password || '')
  if (value.length < 8) return 'Use at least 8 characters.'
  if (value.length > 128) return 'Use at most 128 characters.'
  if (!/[A-Za-z]/.test(value) || !/\d/.test(value)) return 'Include at least one letter and one number.'
  return ''
}
