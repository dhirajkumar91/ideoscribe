import { useEffect } from 'react'

export const APP_NAME = 'Ideoscribe'

// Shows the current page in the browser tab, "<page> - Ideoscribe",
// like the Claude and ChatGPT tabs. No page title leaves just the app name.
export default function useDocumentTitle(pageTitle) {
  useEffect(() => {
    const page = (pageTitle || '').trim()
    document.title = page ? `${page} - ${APP_NAME}` : APP_NAME
  }, [pageTitle])
}
