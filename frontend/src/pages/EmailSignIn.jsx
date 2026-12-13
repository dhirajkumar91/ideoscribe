import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import AuthShell, { BackLink, Field, FormError, PasswordField, SubmitButton } from '../components/AuthShell'
import { CodeInput, CodeSentNote, ResendCode } from '../components/CodeEntry'
import { destinationAfterSignIn, useAuth } from '../auth/authContext'
import { completeEmailSignup, requestEmailCode, verifyEmailCode } from '../services/authService'
import useDocumentTitle from '../hooks/useDocumentTitle'
import { PASSWORD_HINT, emailProblem, passwordProblem } from '../utils/accountRules'

// "Continue with email": email -> 6-digit code -> signed in. An email with no
// account yet gets one more step (name and password) to finish signing up.
export default function EmailSignIn() {
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [step, setStep] = useState('email')
  const [email, setEmail] = useState(location.state?.email || '')
  const [code, setCode] = useState('')
  const [delivery, setDelivery] = useState('email')
  const [signupToken, setSignupToken] = useState('')
  const [profile, setProfile] = useState({ fullName: '', password: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useDocumentTitle(step === 'profile' ? 'Finish signing up' : 'Continue with email')

  function finish(session) {
    const user = acceptSession(session)
    navigate(destinationAfterSignIn(user, location.state?.from), { replace: true })
  }

  async function handleEmail(event) {
    event.preventDefault()
    const problem = emailProblem(email)
    if (problem) return setError(problem)
    setBusy(true)
    setError('')
    try {
      setDelivery((await requestEmailCode({ email: email.trim() })).delivery)
      setCode('')
      setStep('code')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleCode(event, value = code) {
    event?.preventDefault()
    if (value.length !== 6) return setError('Enter the 6-digit code from the email.')
    setBusy(true)
    setError('')
    try {
      const result = await verifyEmailCode({ email: email.trim(), code: value })
      if (result.status === 'signed_in') return finish(result)
      setSignupToken(result.signup_token)
      setStep('profile')
      setBusy(false)
    } catch (err) {
      setError(err.message)
      setCode('')
      setBusy(false)
    }
  }

  async function handleProfile(event) {
    event.preventDefault()
    if (!profile.fullName.trim()) return setError('Enter your name.')
    const problem = passwordProblem(profile.password)
    if (problem) return setError(problem)
    setBusy(true)
    setError('')
    try {
      finish(await completeEmailSignup({
        email: email.trim(),
        signupToken,
        fullName: profile.fullName.trim(),
        password: profile.password,
      }))
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  if (step === 'profile') {
    return (
      <AuthShell title="Finish signing up" subtitle={`${email.trim()} is confirmed. Add your name and a password to create your account.`}>
        <form onSubmit={handleProfile} noValidate className="space-y-4">
          <FormError message={error} />
          <Field id="email-signup-name" label="Full name" autoComplete="name" autoFocus maxLength={120} value={profile.fullName} onChange={(event) => setProfile((current) => ({ ...current, fullName: event.target.value }))} />
          <PasswordField id="email-signup-password" label="Password" autoComplete="new-password" maxLength={128} hint={PASSWORD_HINT} value={profile.password} onChange={(event) => setProfile((current) => ({ ...current, password: event.target.value }))} />
          <SubmitButton busy={busy} busyLabel="Creating account…">Create account</SubmitButton>
        </form>
      </AuthShell>
    )
  }

  if (step === 'code') {
    return (
      <AuthShell title="Check your email" subtitle="Enter the code to continue.">
        <CodeSentNote email={email.trim()} delivery={delivery} />
        <form onSubmit={handleCode} noValidate className="space-y-5">
          <FormError message={error} />
          <CodeInput value={code} onChange={setCode} onComplete={(value) => handleCode(null, value)} disabled={busy} invalid={Boolean(error)} />
          <SubmitButton busy={busy} busyLabel="Checking…">Continue</SubmitButton>
        </form>
        <div className="mt-4">
          <ResendCode onResend={() => requestEmailCode({ email: email.trim() })} />
        </div>
        <BackLink onClick={() => { setStep('email'); setError('') }}>Use a different email</BackLink>
      </AuthShell>
    )
  }

  return (
    <AuthShell
      title="Continue with email"
      subtitle="We'll email you a 6-digit code to sign in, or to create an account if you're new."
      footer={
        <>
          Prefer your password?{' '}
          <Link to="/login" state={location.state} className="font-semibold text-indigo-700 hover:underline">Sign in with password</Link>
        </>
      }
    >
      <form onSubmit={handleEmail} noValidate className="space-y-4">
        <FormError message={error} />
        <Field id="email-signin-email" label="Email" type="email" autoComplete="email" autoFocus maxLength={254} value={email} onChange={(event) => { setEmail(event.target.value); setError('') }} placeholder="you@example.com" />
        <SubmitButton busy={busy} busyLabel="Sending code…">Send code</SubmitButton>
      </form>
    </AuthShell>
  )
}
