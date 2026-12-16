import { createContext, useContext } from 'react'

export const AuthContext = createContext(null)

/**
 * { user, status, isAdmin, login, acceptSession, logout, updateProfile }
 * acceptSession({ access_token, user }) signs in with a session from any flow.
 * status: 'loading' while the stored session is checked, then 'ready'.
 */
export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>.')
  return value
}

/** Where a user lands after signing in, by role. */
export function homeFor(user) {
  return user?.role === 'admin' ? '/admin' : '/'
}

/** Where to go after signing in: back to the page the user came from, unless
 * that page is not for their role (a normal user who followed an /admin link
 * goes home instead). Used by the sign-in page and the GuestOnly guard, which
 * both react to the same sign-in and must agree. */
export function destinationAfterSignIn(user, from) {
  const path = from?.pathname
  if (!path || path === '/login' || path === '/register') return homeFor(user)
  // The search home is open to guests, so most sign-ins start there. For an
  // admin it is not "where they came from": their home is the admin workspace.
  if (path === '/' && user.role === 'admin') return homeFor(user)
  if (path.startsWith('/admin') && user.role !== 'admin') return homeFor(user)
  return `${path}${from.search || ''}${from.hash || ''}`
}
