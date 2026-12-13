import { useCallback, useEffect, useMemo, useState } from 'react'
import { AuthContext } from './authContext'
import { hideSplashScreen } from '../components/splashScreen'
import * as authApi from '../services/authService'
import {
  AUTH_EXPIRED_EVENT,
  clearToken,
  getCachedUser,
  getToken,
  setCachedUser,
  setToken,
} from '../services/authToken'

// Longest the launch screen waits for the server when there is a token but
// no remembered account (a slow or restarting backend must not block the app).
const RESTORE_WAIT_MS = 4000

export default function AuthProvider({ children }) {
  // Open straight away as the last confirmed account; the server re-checks
  // the token below and every request is still authorised server-side.
  const [user, setUser] = useState(() => (getToken() ? getCachedUser() : null))
  const [status, setStatus] = useState(() => (getToken() && !getCachedUser() ? 'loading' : 'ready'))

  // Confirm the stored token with the server.
  useEffect(() => {
    if (!getToken()) return undefined
    let cancelled = false
    const giveUp = window.setTimeout(() => setStatus('ready'), RESTORE_WAIT_MS)
    authApi
      .fetchCurrentUser()
      .then((current) => {
        if (cancelled) return
        if (!current) clearToken()
        setUser(current)
      })
      .catch(() => {
        // Server unreachable: keep the token and any remembered account.
      })
      .finally(() => {
        window.clearTimeout(giveUp)
        if (!cancelled) setStatus('ready')
      })
    return () => {
      cancelled = true
      window.clearTimeout(giveUp)
    }
  }, [])

  // Remember the confirmed account for the next visit.
  useEffect(() => {
    if (user && getToken()) setCachedUser(user)
  }, [user])

  // A request was refused with 401 (expired, revoked or deactivated), or
  // another tab signed out: drop the user so the guards send them to sign in.
  useEffect(() => {
    const signedOut = () => setUser(null)
    const onStorage = (event) => {
      if (event.key === 'ideoscribe-auth-token' && !event.newValue) signedOut()
    }
    window.addEventListener(AUTH_EXPIRED_EVENT, signedOut)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(AUTH_EXPIRED_EVENT, signedOut)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const login = useCallback(async (credentials) => {
    const { access_token: token, user: account } = await authApi.login(credentials)
    setToken(token)
    setUser(account)
    return account
  }, [])

  // Every sign-in path (password, emailed code, sign-up, password reset)
  // ends with a token and the account.
  const acceptSession = useCallback(({ access_token: token, user: account }) => {
    setToken(token)
    setUser(account)
    return account
  }, [])

  const logout = useCallback(async () => {
    await authApi.logout()
    clearToken()
    setUser(null)
  }, [])

  const updateProfile = useCallback(async (details) => {
    const account = await authApi.updateProfile(details)
    setUser(account)
    return account
  }, [])

  // The launch screen (index.html) fades out once we know who the user is.
  useEffect(() => {
    if (status === 'ready') hideSplashScreen()
  }, [status])

  const value = useMemo(
    () => ({ user, status, isAdmin: user?.role === 'admin', login, acceptSession, logout, updateProfile }),
    [user, status, login, acceptSession, logout, updateProfile],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
