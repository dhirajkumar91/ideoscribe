import { useCallback, useEffect, useMemo, useState } from 'react'
import { AuthContext } from './authContext'
import { hideSplashScreen } from '../components/splashScreen'
import * as authApi from '../services/authService'
import { AUTH_EXPIRED_EVENT, clearToken, getToken, setToken } from '../services/authToken'

export default function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  // With no stored token there is nothing to check.
  const [status, setStatus] = useState(() => (getToken() ? 'loading' : 'ready'))

  // Restore the session from a stored token.
  useEffect(() => {
    if (!getToken()) return undefined
    let cancelled = false
    authApi
      .fetchCurrentUser()
      .then((current) => {
        if (cancelled) return
        if (!current) clearToken()
        setUser(current)
      })
      .catch(() => {
        // Server unreachable: keep the token, show the sign-in page for now.
        if (!cancelled) setUser(null)
      })
      .finally(() => {
        if (!cancelled) setStatus('ready')
      })
    return () => {
      cancelled = true
    }
  }, [])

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
