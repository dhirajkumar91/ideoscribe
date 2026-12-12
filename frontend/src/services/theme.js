// Light/dark preference for the user workspace.
// A saved choice wins; without one the operating system's setting is used.
// index.html applies the same rule before React loads, to avoid a flash.

export const THEME_STORAGE_KEY = 'topicdoc-theme'

const systemQuery = () => window.matchMedia('(prefers-color-scheme: dark)')

export function getSavedTheme() {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY)
    return value === 'dark' || value === 'light' ? value : null
  } catch {
    return null
  }
}

export function saveTheme(theme) {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme)
  } catch {
    // Storage unavailable (private mode): the choice lasts for this visit only.
  }
}

// "System": forget the saved choice and follow the operating system again.
export function clearSavedTheme() {
  try {
    window.localStorage.removeItem(THEME_STORAGE_KEY)
  } catch {
    // nothing stored
  }
}

export function getSystemTheme() {
  return systemQuery().matches ? 'dark' : 'light'
}

export function getInitialTheme() {
  return getSavedTheme() || getSystemTheme()
}

// Calls onChange('dark' | 'light') when the OS setting changes.
export function watchSystemTheme(onChange) {
  const query = systemQuery()
  const handler = (event) => onChange(event.matches ? 'dark' : 'light')
  query.addEventListener('change', handler)
  return () => query.removeEventListener('change', handler)
}
