import { Navigate, Outlet, useLocation, useOutletContext } from 'react-router-dom'
import { destinationAfterSignIn, useAuth } from './authContext'

// While the stored session is checked, the launch screen from index.html is
// still on top (it is faded out by AuthProvider), so this only holds the page
// background underneath it.
function FullPageLoader() {
  return <div className="h-screen h-dvh bg-slate-50" aria-busy="true" />
}

/** Pages open to guests: wait until the stored session has been checked, so
 * a signed-in user never sees the guest version flash first. */
export function WaitForAuth() {
  const outletContext = useOutletContext()
  const { status } = useAuth()
  if (status === 'loading') return <FullPageLoader />
  return <Outlet context={outletContext} />
}

/** Any signed-in user (admins included). Others go to /login and come back after. */
export function RequireAuth() {
  const outletContext = useOutletContext()
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  return <Outlet context={outletContext} />
}

/** Admins only. Signed-out users sign in first; normal users go to their home. */
export function RequireAdmin() {
  const outletContext = useOutletContext()
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  if (user.role !== 'admin') return <Navigate to="/" replace state={{ forbidden: true }} />
  return <Outlet context={outletContext} />
}

/** The search page, "/" and "/research/:sessionId".
 *
 * A saved chat needs a signed-in user. An admin who opens the home fresh
 * (typed URL, bookmark, new tab) lands in the admin workspace; in-app links
 * carry a history key, so admins can still search on purpose.
 *
 * One guard for both routes, so when a new chat moves to its own URL React
 * keeps the same page mounted: separate guards would unmount it and cancel
 * the answer being written. */
export function SearchRouteGuard() {
  const outletContext = useOutletContext()
  const { user, status } = useAuth()
  const location = useLocation()
  if (location.pathname.startsWith('/research/')) {
    if (status === 'loading') return <FullPageLoader />
    if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  } else if (user?.role === 'admin' && location.key === 'default') {
    return <Navigate to="/admin" replace />
  }
  return <Outlet context={outletContext} />
}

/** Sign-in and sign-up pages: an already signed-in user is sent home. */
export function GuestOnly() {
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (user) return <Navigate to={destinationAfterSignIn(user, location.state?.from)} replace />
  return <Outlet />
}
