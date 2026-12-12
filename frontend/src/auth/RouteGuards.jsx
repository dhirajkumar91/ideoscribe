import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { destinationAfterSignIn, useAuth } from './authContext'
import BrandMark, { BRAND_INK } from '../components/BrandMark'

function FullPageLoader() {
  return (
    <div className="flex h-screen h-dvh items-center justify-center bg-slate-50" role="status" aria-label="Loading">
      <BrandMark size={40} className={`${BRAND_INK} animate-pulse`} />
    </div>
  )
}

/** Pages open to guests: wait until the stored session has been checked, so
 * a signed-in user never sees the guest version flash first. */
export function WaitForAuth() {
  const { status } = useAuth()
  if (status === 'loading') return <FullPageLoader />
  return <Outlet />
}

/** Any signed-in user (admins included). Others go to /login and come back after. */
export function RequireAuth() {
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  return <Outlet />
}

/** Admins only. Signed-out users sign in first; normal users go to their home. */
export function RequireAdmin() {
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (!user) return <Navigate to="/login" replace state={{ from: location }} />
  if (user.role !== 'admin') return <Navigate to="/" replace state={{ forbidden: true }} />
  return <Outlet />
}

/** Sign-in and sign-up pages: an already signed-in user is sent home. */
export function GuestOnly() {
  const { user, status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <FullPageLoader />
  if (user) return <Navigate to={destinationAfterSignIn(user, location.state?.from)} replace />
  return <Outlet />
}
