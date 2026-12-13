import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BrandLockup } from '../components/BrandMark'
import ThemeToggle from '../components/ThemeToggle'
import { useAuth } from '../auth/authContext'
import useDocumentTitle from '../hooks/useDocumentTitle'
import UserSearch from './UserSearch'

// Public page for a shared chat link (/share/:token): anyone can read it,
// signed in or not. The chat is read-only.
export default function SharedChat() {
  const { token } = useParams()
  const { user } = useAuth()
  const [info, setInfo] = useState(null)
  useDocumentTitle(info?.title || 'Shared chat')

  return (
    <div className="flex h-screen h-dvh flex-col bg-slate-50 text-slate-800">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-slate-200 px-4 sm:px-6">
        <Link to="/" aria-label="Ideoscribe home" className="min-w-0">
          <BrandLockup />
        </Link>
        <div className="flex shrink-0 items-center gap-2">
          <ThemeToggle />
          {user ? (
            <Link to="/" className="rounded-full bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700">
              Open Ideoscribe
            </Link>
          ) : (
            <>
              <Link to="/login" className="rounded-full bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white">
                Log in
              </Link>
              <Link to="/register" className="hidden rounded-full border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-100 sm:inline-flex">
                Sign up for free
              </Link>
            </>
          )}
        </div>
      </header>

      {info && (
        <div className="shrink-0 px-4 pt-6 sm:px-6 lg:px-8">
          <div className="mx-auto max-w-5xl border-b border-slate-200 pb-4">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{info.title}</h1>
            <p className="mt-1 text-sm text-slate-500">
              Shared chat ·{' '}
              {new Date(info.shared_at).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })}
            </p>
          </div>
        </div>
      )}

      <main className="relative min-h-0 flex-1 overflow-clip">
        <UserSearch sharedToken={token} instanceKey={token} onSharedLoaded={setInfo} />
      </main>
    </div>
  )
}
