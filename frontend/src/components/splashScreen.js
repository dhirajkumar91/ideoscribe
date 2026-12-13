// Fades out the launch screen defined in index.html once the app is ready.
// It stays at least MIN_VISIBLE_MS after the page started loading, so a fast
// load shows a deliberate, smooth reveal instead of a one-frame flash.
const MIN_VISIBLE_MS = 650
const FADE_MS = 450

let dismissed = false

export function hideSplashScreen() {
  if (dismissed) return
  dismissed = true
  const splash = document.getElementById('splash')
  if (!splash) return

  const wait = Math.max(0, MIN_VISIBLE_MS - performance.now())
  window.setTimeout(() => {
    splash.classList.add('splash--leave')
    splash.setAttribute('aria-hidden', 'true')
    window.setTimeout(() => splash.remove(), FADE_MS + 50)
  }, wait)
}
