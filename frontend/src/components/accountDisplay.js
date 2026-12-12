import { Monitor, Moon, Sun } from 'lucide-react'

export const THEME_OPTIONS = [
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
  { value: 'system', label: 'System', Icon: Monitor },
]

/** "Dhiraj Rai" -> "DR"; falls back to the email's first letter. */
export function initials(user) {
  const source = (user?.full_name || user?.email || '?').trim()
  const parts = source.split(/\s+/).filter(Boolean)
  return ((parts[0]?.[0] || '') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase() || '?'
}

export function roleLabel(user) {
  return user?.role === 'admin' ? 'Administrator' : 'User'
}
