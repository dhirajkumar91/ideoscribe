import { useSyncExternalStore } from 'react'
import { clearSavedTheme, getSavedTheme, getSystemTheme, saveTheme, watchSystemTheme } from '../services/theme'

// The app-wide appearance, shared by every component through one store (the
// toggle can live in a menu or dialog that is not always mounted).
// preference: 'light' | 'dark' | 'system'; theme: the mode actually shown.
// The .dark class goes on <body>, not <html>: see the dark mode notes in index.css.

let preference = getSavedTheme() || 'system'
let systemTheme = getSystemTheme()
const listeners = new Set()

const resolved = () => (preference === 'system' ? systemTheme : preference)
let snapshot = { preference, theme: resolved() }

function publish() {
  snapshot = { preference, theme: resolved() }
  document.body.classList.toggle('dark', snapshot.theme === 'dark')
  listeners.forEach((listener) => listener())
}

watchSystemTheme((next) => {
  systemTheme = next
  if (preference === 'system') publish()
})

export function setThemePreference(next) {
  preference = next
  if (next === 'system') clearSavedTheme()
  else saveTheme(next)
  publish()
}

function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export default function useTheme() {
  const { preference: current, theme } = useSyncExternalStore(subscribe, () => snapshot, () => snapshot)
  return {
    preference: current,
    theme,
    setPreference: setThemePreference,
    toggleTheme: () => setThemePreference(theme === 'dark' ? 'light' : 'dark'),
  }
}
