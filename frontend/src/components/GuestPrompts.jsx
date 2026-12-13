import { Link, useLocation } from 'react-router-dom'
import { LogIn } from 'lucide-react'
import ThemeToggle from './ThemeToggle'

// Shown to guests (signed out). Guests can search, but nothing is saved, so
// these invite them to sign in, as ChatGPT does for logged-out visitors.

// Top-right of the user workspace: theme, Log in, Sign up.
export function GuestHeaderActions() {
  const location = useLocation()
  return (
    <div className="flex items-center gap-2">
      <ThemeToggle />
      <Link
        to="/login"
        state={{ from: location }}
        className="rounded-full bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
      >
        Log in
      </Link>
      <Link
        to="/register"
        className="hidden rounded-full border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-100 sm:inline-flex"
      >
        Sign up for free
      </Link>
    </div>
  )
}

// Bottom of the sidebar, where the account sits for signed-in users.
export function GuestSidebarPrompt({ compact = false }) {
  const location = useLocation()
  if (compact) {
    return (
      <Link
        to="/login"
        state={{ from: location }}
        aria-label="Log in"
        title="Log in to save your research"
        className="flex h-10 w-full items-center justify-center rounded-xl text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
      >
        <LogIn size={19} />
      </Link>
    )
  }
  return (
    <div className="px-2 py-2">
      <p className="text-sm font-semibold text-slate-900">Save your research</p>
      <p className="mt-1 text-xs leading-relaxed text-slate-500">
        Log in to keep your chats in Recents, organise them in projects and use the paper analysis tools.
      </p>
      <Link
        to="/login"
        state={{ from: location }}
        className="mt-3 flex w-full items-center justify-center rounded-full bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
      >
        Log in
      </Link>
      <Link
        to="/register"
        className="mt-2 flex w-full items-center justify-center rounded-full border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
      >
        Sign up for free
      </Link>
    </div>
  )
}
