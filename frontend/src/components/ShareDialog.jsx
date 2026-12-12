import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, Copy, Globe, Link2, LoaderCircle, RefreshCw, Trash2, X } from 'lucide-react'
import { getShareStatus, shareChat, shareUrl, unshareChat } from '../services/activityService'

function formatDate(value) {
  if (!value) return ''
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

// Share a chat as a public, read-only link (like ChatGPT's shared links).
// The link shows the chat as it was when shared; "Update link" adds newer
// questions, "Delete link" takes it offline.
export default function ShareDialog({ sessionId, title, onClose }) {
  const [state, setState] = useState({ loading: true, link: null })
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const dialogRef = useRef(null)

  useEffect(() => {
    let cancelled = false
    getShareStatus(sessionId)
      .then((status) => { if (!cancelled) setState({ loading: false, link: status.link }) })
      .catch((err) => {
        if (!cancelled) {
          setError(err.message)
          setState({ loading: false, link: null })
        }
      })
    return () => { cancelled = true }
  }, [sessionId])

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

  async function run(kind, action) {
    setBusy(kind)
    setError('')
    try {
      await action()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy('')
    }
  }

  const createOrUpdate = (kind) => run(kind, async () => {
    const status = await shareChat(sessionId)
    setState({ loading: false, link: status.link })
    if (kind === 'create') await copy(status.link.token)
  })

  const remove = () => run('delete', async () => {
    await unshareChat(sessionId)
    setState({ loading: false, link: null })
  })

  async function copy(token = state.link?.token) {
    if (!token) return
    try {
      await navigator.clipboard.writeText(shareUrl(token))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard blocked: the link stays selectable in the box.
    }
  }

  const link = state.link
  const url = link ? shareUrl(link.token) : ''

  return createPortal(
    // Backdrop is a sibling, not a parent: see ConfirmDialog for why.
    <div className="fixed inset-0 z-[80] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden="true" />
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="share-title"
        className="animate-result-enter relative w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl outline-none"
      >
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 id="share-title" className="text-base font-semibold text-slate-900">Share chat</h2>
            <p className="mt-0.5 truncate text-sm text-slate-500" title={title}>{title || 'Untitled chat'}</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="-mr-1.5 -mt-1 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800">
            <X size={18} />
          </button>
        </div>

        <div className="mt-4 flex items-start gap-3 rounded-xl bg-slate-50 px-4 py-3 text-sm text-slate-600">
          <Globe size={18} className="mt-0.5 shrink-0 text-slate-400" />
          <p>
            Anyone with the link can view this chat, without signing in. Questions you ask after sharing stay
            private until you update the link.
          </p>
        </div>

        {error && (
          <p role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
        )}

        {state.loading ? (
          <div className="mt-5 flex items-center justify-center gap-2 py-4 text-sm text-slate-500">
            <LoaderCircle size={16} className="animate-spin" /> Checking link…
          </div>
        ) : link ? (
          <div className="mt-5">
            <div className="flex items-center gap-2 rounded-xl border border-slate-300 bg-white p-1.5 pl-3">
              <Link2 size={16} className="shrink-0 text-slate-400" />
              <input
                readOnly
                value={url}
                onFocus={(event) => event.target.select()}
                aria-label="Share link"
                className="min-w-0 flex-1 bg-transparent text-sm text-slate-700 outline-none"
              />
              <button
                type="button"
                onClick={() => copy()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700"
              >
                {copied ? <Check size={15} /> : <Copy size={15} />} {copied ? 'Copied' : 'Copy link'}
              </button>
            </div>
            <p className="mt-2 text-xs text-slate-500">
              Shows {link.question_count} question{link.question_count === 1 ? '' : 's'} · last updated {formatDate(link.updated_at)}
            </p>
            <div className="mt-5 flex flex-wrap justify-between gap-2">
              <button
                type="button"
                onClick={remove}
                disabled={Boolean(busy)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 px-3 py-2 text-sm font-medium text-red-700 transition hover:bg-red-50 disabled:opacity-60"
              >
                {busy === 'delete' ? <LoaderCircle size={15} className="animate-spin" /> : <Trash2 size={15} />} Delete link
              </button>
              <button
                type="button"
                onClick={() => createOrUpdate('update')}
                disabled={Boolean(busy)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
              >
                {busy === 'update' ? <LoaderCircle size={15} className="animate-spin" /> : <RefreshCw size={15} />} Update link
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-5 flex justify-end">
            <button
              type="button"
              onClick={() => createOrUpdate('create')}
              disabled={Boolean(busy)}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-60"
            >
              {busy === 'create' ? <LoaderCircle size={15} className="animate-spin" /> : <Link2 size={15} />} Create and copy link
            </button>
          </div>
        )}
      </div>
    </div>,
    document.body,
  )
}
