import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import AuthShell, { ContinueWithEmail, Field, FormError, PasswordField, SubmitButton } from '../components/AuthShell'
import { destinationAfterSignIn, useAuth } from '../auth/authContext'
import useDocumentTitle from '../hooks/useDocumentTitle'

export default function Login() {
  useDocumentTitle('Sign in')
  const { login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState(location.state?.email || '')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter your email and password.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const user = await login({ email: email.trim(), password })
      navigate(destinationAfterSignIn(user, location.state?.from), { replace: true })
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <AuthShell
      title="Sign in"
      subtitle="Welcome back to Ideoscribe."
      footer={
        <>
          New to Ideoscribe?{' '}
          <Link to="/register" state={location.state} className="font-semibold text-indigo-700 hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        <FormError message={error} />
        <Field
          id="login-email"
          label="Email"
          type="email"
          autoComplete="email"
          autoFocus
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder="you@example.com"
        />
        <PasswordField
          id="login-password"
          label="Password"
          autoComplete="current-password"
          labelAction={
            <Link to="/forgot-password" state={{ ...location.state, email: email.trim() }} className="text-xs font-semibold text-indigo-700 hover:underline">
              Forgot password?
            </Link>
          }
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <SubmitButton busy={busy} busyLabel="Signing in…">Sign in</SubmitButton>
      </form>
      <ContinueWithEmail state={location.state} />
      <div className="mt-5 border-t border-slate-100 pt-4 text-center">
        <Link to="/" className="text-sm font-medium text-slate-500 hover:text-slate-800 hover:underline">
          Continue without an account
        </Link>
        <p className="mt-1 text-xs text-slate-400">You can search, but your chats won&apos;t be saved.</p>
      </div>
    </AuthShell>
  )
}
