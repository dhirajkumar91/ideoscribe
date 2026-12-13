import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate } from 'react-router-dom'
import { BookOpen, ChevronsUpDown, LogOut, Settings, ShieldCheck } from 'lucide-react'
import { useAuth } from '../auth/authContext'
import useTheme from '../hooks/useTheme'
import SettingsDialog from './SettingsDialog'
import { THEME_OPTIONS, initials, roleLabel } from './accountDisplay'

const MENU_WIDTH = 272

// The signed-in user at the bottom of the sidebar (as in Claude, ChatGPT and
// Gemini). Clicking opens a menu with settings, appearance, the other
// workspace (admins) and sign out.
// workspace: the layout it sits in, "user" or "admin". compact: icon rail.
export default function SidebarAccount({ workspace = 'user', compact = false, onNavigate }) {
  const { user, isAdmin, logout } = useAuth()
  const { preference, setPreference } = useTheme()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const [position, setPosition] = useState(null)
  const buttonRef = useRef(null)
  const menuRef = useRef(null)

  // The sidebar clips its contents (overflow-hidden), so the menu is portalled
  // to <body> and placed just above the button.
  const place = useCallback(() => {
    const rect = buttonRef.current?.getBoundingClientRect()
    if (!rect) return
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - MENU_WIDTH - 8))
    setPosition({ left, bottom: window.innerHeight - rect.top + 8 })
  }, [])

  useLayoutEffect(() => {
    if (open) place()
  }, [open, place])

  useEffect(() => {
    if (!open) return undefined
    function handlePointerDown(event) {
      if (!menuRef.current?.contains(event.target) && !buttonRef.current?.contains(event.target)) setOpen(false)
    }
    function handleKeyDown(event) {
      if (event.key === 'Escape') {
        setOpen(false)
        buttonRef.current?.focus()
      }
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    window.addEventListener('resize', place)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('resize', place)
    }
  }, [open, place])

  const closeSettings = useCallback(() => setSettingsOpen(false), [])

  if (!user) return null

  // After signing out, land on the home page (search as a guest), like
  // ChatGPT. Leave the current page first: a signed-in-only page would
  // otherwise redirect to the sign-in page the moment the user is cleared.
  async function handleSignOut() {
    setSigningOut(true)
    setOpen(false)
    setSettingsOpen(false)
    navigate('/', { replace: true })
    await logout()
  }

  function openSettings() {
    setOpen(false)
    setSettingsOpen(true)
  }

  const itemClass =
    'flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition hover:bg-slate-100 focus-visible:bg-slate-100 focus-visible:outline-none'

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account: ${user.full_name}`}
        title={compact ? `${user.full_name} · ${roleLabel(user)}` : undefined}
        className={`flex w-full items-center rounded-xl text-left transition hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-indigo-500 ${
          open ? 'bg-slate-100' : ''
        } ${compact ? 'justify-center p-1' : 'gap-3 px-2 py-1.5'}`}
      >
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-sm font-semibold text-white">
          {initials(user)}
        </span>
        {!compact && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-semibold text-slate-800">{user.full_name}</span>
              <span className="block truncate text-xs text-slate-500">{roleLabel(user)}</span>
            </span>
            <ChevronsUpDown size={16} className="shrink-0 text-slate-400" />
          </>
        )}
      </button>

      {open && position && createPortal(
        <div
          ref={menuRef}
          role="menu"
          aria-label="Account"
          style={{ left: position.left, bottom: position.bottom, width: MENU_WIDTH }}
          className="fixed z-[70] rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl"
        >
          <div className="px-3 pb-2 pt-1.5">
            <p className="truncate text-sm text-slate-500">{user.email}</p>
            {isAdmin && (
              <span className="mt-1.5 inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                <ShieldCheck size={11} /> Administrator
              </span>
            )}
          </div>

          <div className="border-t border-slate-100 pt-1.5">
            <button type="button" role="menuitem" onClick={openSettings} className={itemClass}>
              <Settings size={16} className="text-slate-500" /> Settings
            </button>
            {isAdmin && workspace === 'user' && (
              <Link to="/admin" role="menuitem" onClick={() => { setOpen(false); onNavigate?.() }} className={itemClass}>
                <ShieldCheck size={16} className="text-slate-500" /> Admin workspace
              </Link>
            )}
            {workspace === 'admin' && (
              <Link to="/" role="menuitem" onClick={() => { setOpen(false); onNavigate?.() }} className={itemClass}>
                <BookOpen size={16} className="text-slate-500" /> Research workspace
              </Link>
            )}
          </div>

          <div className="mt-1.5 border-t border-slate-100 px-3 pb-1 pt-2.5">
            <p id="account-theme-label" className="mb-2 text-xs font-medium text-slate-500">Appearance</p>
            <div role="radiogroup" aria-labelledby="account-theme-label" className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1">
              {THEME_OPTIONS.map(({ value, label, Icon }) => {
                const selected = preference === value
                return (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => setPreference(value)}
                    className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-medium transition ${
                      selected ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    <Icon size={13} /> {label}
                  </button>
                )
              })}
            </div>
          </div>

          <div className="mt-2 border-t border-slate-100 pt-1.5">
            <button type="button" role="menuitem" onClick={handleSignOut} disabled={signingOut} className={`${itemClass} disabled:opacity-60`}>
              <LogOut size={16} className="text-slate-500" /> {signingOut ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        </div>,
        document.body,
      )}

      {settingsOpen && <SettingsDialog onClose={closeSettings} onSignOut={handleSignOut} />}
    </>
  )
}
