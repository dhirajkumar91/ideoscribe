import { useEffect, useMemo, useRef, useState } from 'react'
import { LoaderCircle, MessageSquare, Search, SquarePen, X as CloseIcon } from 'lucide-react'
import { listActivity } from '../services/activityService'

// Search previous chats, like the search palettes in Claude and ChatGPT.
// Empty box: the most recent chats. Typing: a server search over chat titles
// and every question asked in them. Arrow keys move, Enter opens, Esc closes.

const RESULT_LIMIT = 20
const RECENT_LIMIT = 8
const DEBOUNCE_MS = 200

function relativeDate(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const days = Math.floor((Date.now() - date.getTime()) / 86_400_000)
  if (days <= 0) return 'Today'
  if (days === 1) return 'Yesterday'
  if (days < 7) return `${days} days ago`
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    ...(date.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }),
  })
}

// Bold every case-insensitive occurrence of `term` in `text`.
function Highlight({ text, term }) {
  const needle = term.trim().toLowerCase()
  if (!needle) return text
  const parts = []
  const lower = text.toLowerCase()
  let from = 0
  let index = lower.indexOf(needle)
  while (index !== -1) {
    if (index > from) parts.push(text.slice(from, index))
    parts.push(
      <mark key={index} className="rounded-[3px] bg-transparent font-semibold text-slate-950">
        {text.slice(index, index + needle.length)}
      </mark>,
    )
    from = index + needle.length
    index = lower.indexOf(needle, from)
  }
  if (from < text.length) parts.push(text.slice(from))
  return parts
}

function Kbd({ children }) {
  return (
    <kbd className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-sans text-[11px] font-medium text-slate-500">
      {children}
    </kbd>
  )
}

export default function ChatSearchDialog({ recents, onOpenChat, onNewChat, onClose }) {
  const inputRef = useRef(null)
  const listRef = useRef(null)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null) // null: not searched yet
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState(false)
  const [active, setActive] = useState(0)

  const term = query.trim()

  // Focus the box on open; give focus back on close.
  useEffect(() => {
    const previouslyFocused = document.activeElement
    inputRef.current?.focus()
    return () => previouslyFocused?.focus?.()
  }, [])

  // Debounced server search; an older request is cancelled by a newer one.
  useEffect(() => {
    if (!term) return undefined
    const controller = new AbortController()
    const timer = setTimeout(() => {
      setSearching(true)
      setError(false)
      listActivity({ limit: RESULT_LIMIT, query: term, signal: controller.signal })
        .then((page) => setResults(page.items))
        .catch((err) => {
          if (err?.name !== 'AbortError') setError(true)
        })
        .finally(() => {
          if (!controller.signal.aborted) setSearching(false)
        })
    }, DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
      setSearching(false)
    }
  }, [term])

  const items = useMemo(
    () => (term ? results || [] : recents.slice(0, RECENT_LIMIT)),
    [term, results, recents],
  )
  // The "New chat" action sits after the chats in keyboard order.
  const optionCount = items.length + 1
  const activeIndex = Math.min(active, optionCount - 1)

  function choose(index) {
    if (index < items.length) onOpenChat(items[index])
    else onNewChat()
  }

  function handleKeyDown(event) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((activeIndex + 1) % optionCount)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((activeIndex - 1 + optionCount) % optionCount)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      choose(activeIndex)
    } else if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
    }
  }

  // Keep the highlighted row in view while moving with the keyboard.
  useEffect(() => {
    listRef.current?.querySelector(`[data-index="${activeIndex}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex])

  const optionId = (index) => `chat-search-option-${index}`
  const showNoMatches = term && results && !results.length && !searching && !error

  return (
    // Backdrop is a sibling of the panel (see ConfirmDialog for why).
    <div className="fixed inset-0 z-[80] flex items-start justify-center p-4 pt-[12vh]">
      <div className="absolute inset-0 bg-slate-950/50 backdrop-blur-[2px]" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Search chats"
        onKeyDown={handleKeyDown}
        className="animate-result-enter relative flex max-h-[70vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
      >
        <div className="flex items-center gap-3 border-b border-slate-200 px-5 py-4">
          {searching
            ? <LoaderCircle size={18} className="shrink-0 animate-spin text-slate-400" aria-hidden="true" />
            : <Search size={18} className="shrink-0 text-slate-400" aria-hidden="true" />}
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setActive(0)
            }}
            placeholder="Search chats..."
            aria-label="Search chats"
            role="combobox"
            aria-expanded="true"
            aria-controls="chat-search-list"
            aria-activedescendant={optionId(activeIndex)}
            className="min-w-0 flex-1 bg-transparent text-[15px] text-slate-900 outline-none placeholder:text-slate-400"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search"
            className="shrink-0 rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
          >
            <CloseIcon size={18} />
          </button>
        </div>

        <div ref={listRef} id="chat-search-list" role="listbox" aria-label="Chats" className="min-h-0 flex-1 overflow-y-auto px-2 py-3">
          <p className="px-3 pb-2 text-xs font-medium text-slate-400">{term ? 'Chats' : 'Recents'}</p>

          {items.map((item, index) => (
            <div
              key={item.id}
              id={optionId(index)}
              data-index={index}
              role="option"
              aria-selected={index === activeIndex}
              onMouseMove={() => setActive(index)}
              onClick={() => choose(index)}
              className={`flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 ${index === activeIndex ? 'bg-slate-100' : ''}`}
            >
              <MessageSquare size={17} className="shrink-0 text-slate-400" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-slate-800"><Highlight text={item.title} term={term} /></p>
                {item.matched_query && (
                  <p className="mt-0.5 truncate text-xs text-slate-500"><Highlight text={item.matched_query} term={term} /></p>
                )}
              </div>
              <span className="shrink-0 text-xs text-slate-400">{relativeDate(item.last_activity_at)}</span>
            </div>
          ))}

          {!term && !items.length && <p className="px-3 py-2 text-sm text-slate-500">No chats yet.</p>}
          {showNoMatches && <p className="px-3 py-2 text-sm text-slate-500">No chats match “{term}”.</p>}
          {error && <p className="px-3 py-2 text-sm text-red-600">Couldn’t search your chats. Please try again.</p>}

          <p className="px-3 pt-4 pb-2 text-xs font-medium text-slate-400">Actions</p>
          <div
            id={optionId(items.length)}
            data-index={items.length}
            role="option"
            aria-selected={activeIndex === items.length}
            onMouseMove={() => setActive(items.length)}
            onClick={() => choose(items.length)}
            className={`flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-sm text-slate-800 ${activeIndex === items.length ? 'bg-slate-100' : ''}`}
          >
            <SquarePen size={17} className="shrink-0 text-slate-400" aria-hidden="true" />
            New chat
          </div>
        </div>

        <div className="hidden items-center gap-5 border-t border-slate-200 px-5 py-3 text-xs text-slate-500 sm:flex">
          <span className="flex items-center gap-1.5">Open <Kbd>Enter</Kbd></span>
          <span className="flex items-center gap-1.5">Move <Kbd>↑</Kbd><Kbd>↓</Kbd></span>
          <span className="flex items-center gap-1.5">Close <Kbd>Esc</Kbd></span>
        </div>
      </div>
    </div>
  )
}
