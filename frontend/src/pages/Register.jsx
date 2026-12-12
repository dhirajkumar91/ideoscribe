import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import AuthShell, { BackLink, ContinueWithEmail, Field, FormError, PasswordField, SubmitButton } from '../components/AuthShell'
import { CodeInput, CodeSentNote, ResendCode } from '../components/CodeEntry'
import { destinationAfterSignIn, useAuth } from '../auth/authContext'
import { register, verifySignup } from '../services/authService'
import useDocumentTitle from '../hooks/useDocumentTitle'
import { PASSWORD_HINT, emailProblem, passwordProblem } from '../utils/accountRules'

function validate({ fullName, email, password, confirm }) {
  const errors = {}
  if (!fullName.trim()) errors.fullName = 'Enter your name.'
  const emailError = emailProblem(email)
  if (emailError) errors.email = emailError
  const passwordError = passwordProblem(password)
  if (passwordError) errors.password = passwordError
  else if (confirm !== password) errors.confirm = 'Passwords do not match.'
  return errors
}

// Sign-up in two steps: details, then the 6-digit code emailed to confirm the
// address. The account is created only once the code is accepted. Sign-up
// always creates a normal user: there is no role choice, and the server
// rejects any attempt to send one.
export default function Register() {
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [step, setStep] = useState('details')
  const [form, setForm] = useState({ fullName: '', email: '', password: '', confirm: '' })
  const [fieldErrors, setFieldErrors] = useState({})
  const [code, setCode] = useState('')
  const [delivery, setDelivery] = useState('email')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useDocumentTitle(step === 'code' ? 'Confirm your email' : 'Create account')

  const details = () => ({ fullName: form.fullName.trim(), email: form.email.trim(), password: form.password })

  const update = (key) => (event) => {
    setForm((current) => ({ ...current, [key]: event.target.value }))
    if (fieldErrors[key]) setFieldErrors((current) => ({ ...current, [key]: undefined }))
  }

  async function handleDetails(event) {
    event.preventDefault()
    const errors = validate(form)
    setFieldErrors(errors)
    if (Object.keys(errors).length) return
    setBusy(true)
    setError('')
    try {
      setDelivery((await register(details())).delivery)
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
    if (value.length !== 6) {
      setError('Enter the 6-digit code from the email.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const user = acceptSession(await verifySignup({ email: form.email.trim(), code: value }))
      navigate(destinationAfterSignIn(user, location.state?.from), { replace: true })
    } catch (err) {
      setError(err.message)
      setCode('')
      setBusy(false)
    }
  }

  if (step === 'code') {
    return (
      <AuthShell title="Check your email" subtitle="Confirm your email to finish creating your account.">
        <CodeSentNote email={form.email.trim()} delivery={delivery} />
        <form onSubmit={handleCode} noValidate className="space-y-5">
          <FormError message={error} />
          <CodeInput value={code} onChange={setCode} onComplete={(value) => handleCode(null, value)} disabled={busy} invalid={Boolean(error)} />
          <SubmitButton busy={busy} busyLabel="Creating account…">Create account</SubmitButton>
        </form>
        <div className="mt-4">
          <ResendCode onResend={() => register(details())} />
        </div>
        <BackLink onClick={() => { setStep('details'); setError('') }}>Use a different email</BackLink>
      </AuthShell>
    )
  }

  return (
    <AuthShell
      title="Create your account"
      subtitle="Search and analyse the research library."
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" state={location.state} className="font-semibold text-indigo-700 hover:underline">Sign in</Link>
        </>
      }
    >
      <form onSubmit={handleDetails} noValidate className="space-y-4">
        <FormError message={error} />
        <Field id="register-name" label="Full name" autoComplete="name" autoFocus maxLength={120} value={form.fullName} onChange={update('fullName')} error={fieldErrors.fullName} />
        <Field id="register-email" label="Email" type="email" autoComplete="email" maxLength={254} value={form.email} onChange={update('email')} placeholder="you@example.com" error={fieldErrors.email} />
        <PasswordField id="register-password" label="Password" autoComplete="new-password" maxLength={128} value={form.password} onChange={update('password')} hint={PASSWORD_HINT} error={fieldErrors.password} />
        <PasswordField id="register-confirm" label="Confirm password" autoComplete="new-password" maxLength={128} value={form.confirm} onChange={update('confirm')} error={fieldErrors.confirm} />
        <SubmitButton busy={busy} busyLabel="Sending code…">Continue</SubmitButton>
      </form>
      <ContinueWithEmail state={location.state} />
    </AuthShell>
  )
}
