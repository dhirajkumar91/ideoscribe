import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CheckCircle2, LoaderCircle, LogOut, Palette, Shield, UserRound, X } from 'lucide-react'
import { THEME_OPTIONS, initials, roleLabel } from './accountDisplay'
import { Field, FormError, PasswordField } from './AuthShell'
import { useAuth } from '../auth/authContext'
import useTheme from '../hooks/useTheme'
import { changePassword, logoutOtherSessions } from '../services/authService'

const SETTINGS_TABS = [
  { id: 'profile', label: 'Profile', Icon: UserRound },
  { id: 'appearance', label: 'Appearance', Icon: Palette },
  { id: 'security', label: 'Security', Icon: Shield },
]

function Section({ title, description, children }) {
  return (
    <section className="border-b border-slate-100 py-5 first:pt-0 last:border-b-0">
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  )
}

function Success({ message }) {
  if (!message) return null
  return (
    <p role="status" className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-700">
      <CheckCircle2 size={16} className="shrink-0" /> {message}
    </p>
  )
}

const primaryButton =
  'inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60'
const secondaryButton =
  'inline-flex items-center gap-2 rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60'

function ProfileTab() {
  const { user, updateProfile } = useAuth()
  const [name, setName] = useState(user.full_name)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const unchanged = name.trim() === user.full_name

  async function handleSubmit(event) {
    event.preventDefault()
    if (!name.trim()) {
      setError('Name cannot be empty.')
      return
    }
    setBusy(true)
    setError('')
    setSaved('')
    try {
      await updateProfile({ fullName: name.trim() })
      setSaved('Your name has been updated.')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Section title="Your profile">
        <div className="mb-5 flex items-center gap-4">
          <span className="flex h-14 w-14 items-center justify-center rounded-full bg-indigo-600 text-lg font-semibold text-white">
            {initials(user)}
          </span>
          <div className="min-w-0">
            <p className="truncate font-semibold text-slate-900">{user.full_name}</p>
            <p className="truncate text-sm text-slate-500">{user.email}</p>
          </div>
        </div>
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          <FormError message={error} />
          <Success message={saved} />
          <Field id="settings-name" label="Full name" maxLength={120} value={name} onChange={(event) => { setName(event.target.value); setSaved('') }} />
          <Field id="settings-email" label="Email" value={user.email} readOnly disabled hint="Your email is used to sign in and cannot be changed here." />
          <div className="flex justify-end">
            <button type="submit" disabled={busy || unchanged} className={primaryButton}>
              {busy && <LoaderCircle size={15} className="animate-spin" />} Save changes
            </button>
          </div>
        </form>
      </Section>
      <Section title="Account">
        <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-slate-500">Role</dt>
            <dd className="mt-0.5 font-medium text-slate-900">{roleLabel(user)}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Member since</dt>
            <dd className="mt-0.5 font-medium text-slate-900">
              {user.created_at ? new Date(user.created_at).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' }) : '—'}
            </dd>
          </div>
        </dl>
      </Section>
    </>
  )
}

function AppearanceTab() {
  const { preference, setPreference } = useTheme()
  return (
    <Section title="Theme" description="Choose how Ideoscribe looks. System follows your device's setting.">
      <div role="radiogroup" aria-label="Theme" className="grid grid-cols-3 gap-3">
        {THEME_OPTIONS.map(({ value, label, Icon }) => {
          const selected = preference === value
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => setPreference(value)}
              className={`flex flex-col items-center gap-2 rounded-xl border px-3 py-4 text-sm font-medium transition ${
                selected
                  ? 'border-indigo-500 bg-indigo-50 text-indigo-700 ring-2 ring-indigo-500/20'
                  : 'border-slate-200 text-slate-600 hover:border-slate-300 hover:bg-slate-50'
              }`}
            >
              <Icon size={20} />
              {label}
            </button>
          )
        })}
      </div>
    </Section>
  )
}

function SecurityTab({ onSignOut }) {
  const [form, setForm] = useState({ current: '', next: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [othersBusy, setOthersBusy] = useState(false)
  const [othersMessage, setOthersMessage] = useState('')

  const update = (key) => (event) => {
    setForm((current) => ({ ...current, [key]: event.target.value }))
    setSaved('')
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setSaved('')
    if (!form.current) return setError('Enter your current password.')
    if (form.next.length < 8 || !/[A-Za-z]/.test(form.next) || !/\d/.test(form.next)) {
      return setError('New password needs at least 8 characters, with a letter and a number.')
    }
    if (form.next !== form.confirm) return setError('New passwords do not match.')
    setBusy(true)
    setError('')
    try {
      await changePassword({ currentPassword: form.current, newPassword: form.next })
      setForm({ current: '', next: '', confirm: '' })
      setSaved('Password changed. Other devices have been signed out.')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleSignOutOthers() {
    setOthersBusy(true)
    setOthersMessage('')
    try {
      await logoutOtherSessions()
      setOthersMessage('Signed out of all other devices.')
    } catch (err) {
      setOthersMessage(err.message)
    } finally {
      setOthersBusy(false)
    }
  }

  return (
    <>
      <Section title="Change password" description="Changing your password signs you out on every other device.">
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          <FormError message={error} />
          <Success message={saved} />
          <PasswordField id="settings-current-password" label="Current password" autoComplete="current-password" value={form.current} onChange={update('current')} />
          <PasswordField id="settings-new-password" label="New password" autoComplete="new-password" maxLength={128} value={form.next} onChange={update('next')} hint="At least 8 characters, with a letter and a number." />
          <PasswordField id="settings-confirm-password" label="Confirm new password" autoComplete="new-password" maxLength={128} value={form.confirm} onChange={update('confirm')} />
          <div className="flex justify-end">
            <button type="submit" disabled={busy} className={primaryButton}>
              {busy && <LoaderCircle size={15} className="animate-spin" />} Update password
            </button>
          </div>
        </form>
      </Section>
      <Section title="Sessions" description="Signed in somewhere you don't recognise? Sign out everywhere else.">
        {othersMessage && <p role="status" className="mb-3 text-sm text-slate-600">{othersMessage}</p>}
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={handleSignOutOthers} disabled={othersBusy} className={secondaryButton}>
            {othersBusy && <LoaderCircle size={15} className="animate-spin" />} Sign out of other devices
          </button>
          <button type="button" onClick={onSignOut} className="inline-flex items-center gap-2 rounded-lg border border-red-200 px-4 py-2 text-sm font-medium text-red-700 transition hover:bg-red-50">
            <LogOut size={15} /> Sign out
          </button>
        </div>
      </Section>
    </>
  )
}

// Account settings, opened from the account menu at the bottom of the sidebar.
export default function SettingsDialog({ initialTab = 'profile', onClose, onSignOut }) {
  const [tab, setTab] = useState(initialTab)
  const dialogRef = useRef(null)

  useEffect(() => {
    const previouslyFocused = document.activeElement
    dialogRef.current?.focus()
    function handleKeyDown(event) {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown, true)
    return () => {
      window.removeEventListener('keydown', handleKeyDown, true)
      previouslyFocused?.focus?.()
    }
  }, [onClose])

  const current = SETTINGS_TABS.find((item) => item.id === tab) || SETTINGS_TABS[0]

  return createPortal(
    // Backdrop is a sibling, not a parent: see ConfirmDialog for why.
    <div className="fixed inset-0 z-[80] flex items-center justify-center p-0 sm:p-4">
      <div className="absolute inset-0 bg-slate-950/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden="true" />
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-title"
        className="animate-result-enter relative flex h-full w-full flex-col overflow-hidden bg-white shadow-2xl outline-none sm:h-[min(640px,90vh)] sm:max-w-3xl sm:rounded-2xl sm:border sm:border-slate-200"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-slate-200 px-5">
          <h2 id="settings-title" className="text-base font-semibold text-slate-900">Settings</h2>
          <button type="button" onClick={onClose} aria-label="Close settings" className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800">
            <X size={18} />
          </button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
          <nav aria-label="Settings sections" className="flex shrink-0 gap-1 overflow-x-auto border-b border-slate-200 p-2 sm:w-52 sm:flex-col sm:border-b-0 sm:border-r sm:p-3">
            {SETTINGS_TABS.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                aria-current={tab === id ? 'page' : undefined}
                className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                  tab === id ? 'bg-slate-100 text-slate-900' : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`}
              >
                <Icon size={16} className="shrink-0" /> {label}
              </button>
            ))}
          </nav>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
            <h3 className="sr-only">{current.label}</h3>
            {tab === 'profile' && <ProfileTab />}
            {tab === 'appearance' && <AppearanceTab />}
            {tab === 'security' && <SecurityTab onSignOut={onSignOut} />}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
