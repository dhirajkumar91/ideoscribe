import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import AuthShell, { BackLink, Field, FormError, PasswordField, SubmitButton } from '../components/AuthShell'
import { CodeInput, DeliveryNotice, ResendCode } from '../components/CodeEntry'
import { destinationAfterSignIn, useAuth } from '../auth/authContext'
import { confirmPasswordReset, requestPasswordReset } from '../services/authService'
import useDocumentTitle from '../hooks/useDocumentTitle'
import { PASSWORD_HINT, emailProblem, passwordProblem } from '../utils/accountRules'

// Forgotten password: email -> 6-digit code + new password -> signed in.
// Every other session of the account is signed out. (Signed-in users change
// their password in Settings instead, with no code.)
export default function ForgotPassword() {
  useDocumentTitle('Reset password')
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [step, setStep] = useState('email')
  const [email, setEmail] = useState(location.state?.email || '')
  const [code, setCode] = useState('')
  const [delivery, setDelivery] = useState('email')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function handleEmail(event) {
    event.preventDefault()
    const problem = emailProblem(email)
    if (problem) return setError(problem)
    setBusy(true)
    setError('')
    try {
      setDelivery((await requestPasswordReset({ email: email.trim() })).delivery)
      setStep('reset')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleReset(event) {
    event.preventDefault()
    if (code.length !== 6) return setError('Enter the 6-digit code from the email.')
    const problem = passwordProblem(password)
    if (problem) return setError(problem)
    if (password !== confirm) return setError('Passwords do not match.')
    setBusy(true)
    setError('')
    try {
      const user = acceptSession(await confirmPasswordReset({ email: email.trim(), code, newPassword: password }))
      navigate(destinationAfterSignIn(user, location.state?.from), { replace: true })
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  if (step === 'reset') {
    return (
      <AuthShell title="Choose a new password" subtitle="Enter the code we emailed you and your new password.">
        <DeliveryNotice delivery={delivery} />
        <p className="mb-5 text-sm leading-relaxed text-slate-600">
          If an account exists for <span className="font-semibold text-slate-900">{email.trim()}</span>, we&apos;ve sent it a
          6-digit code. It expires in 10 minutes.
        </p>
        <form onSubmit={handleReset} noValidate className="space-y-4">
          <FormError message={error} />
          <CodeInput value={code} onChange={setCode} disabled={busy} invalid={Boolean(error) && code.length !== 6} />
          <PasswordField id="reset-password" label="New password" autoComplete="new-password" maxLength={128} hint={PASSWORD_HINT} value={password} onChange={(event) => setPassword(event.target.value)} />
          <PasswordField id="reset-confirm" label="Confirm new password" autoComplete="new-password" maxLength={128} value={confirm} onChange={(event) => setConfirm(event.target.value)} />
          <SubmitButton busy={busy} busyLabel="Saving…">Reset password and sign in</SubmitButton>
        </form>
        <div className="mt-4">
          <ResendCode onResend={() => requestPasswordReset({ email: email.trim() })} />
        </div>
        <BackLink onClick={() => { setStep('email'); setError(''); setCode('') }}>Use a different email</BackLink>
      </AuthShell>
    )
  }

  return (
    <AuthShell
      title="Forgot your password?"
      subtitle="Enter your account's email and we'll send you a code to reset it."
      footer={
        <>
          Remembered it?{' '}
          <Link to="/login" state={location.state} className="font-semibold text-indigo-700 hover:underline">Back to sign in</Link>
        </>
      }
    >
      <form onSubmit={handleEmail} noValidate className="space-y-4">
        <FormError message={error} />
        <Field id="reset-email" label="Email" type="email" autoComplete="email" autoFocus maxLength={254} value={email} onChange={(event) => { setEmail(event.target.value); setError('') }} placeholder="you@example.com" />
        <SubmitButton busy={busy} busyLabel="Sending code…">Send reset code</SubmitButton>
      </form>
    </AuthShell>
  )
}
