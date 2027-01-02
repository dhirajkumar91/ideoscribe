import { useEffect, useMemo, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import {
  Search,
  ChevronDown,
  ChevronUp,
  Sparkles,
  ArrowUp,
  AudioLines,
  ArrowDown,
  ArrowDownUp,
  Table2,
  Layers,
  Plus,
  FileText,
} from 'lucide-react'
import { getQueryTerms } from '../utils/highlight'
import { cardNumber, describeFilters, describePaperRefs, projectNameSuggestion, searchedFor } from '../utils/chatInterpretation'
import { Link, useLocation, useNavigate, useOutletContext } from 'react-router-dom'
import { useAuth } from '../auth/authContext'
import { getDocumentSummary, searchKnowledgeBase, streamAnswer } from '../services/searchService'
import { getActivity } from '../services/activityService'
import { getSharedChat } from '../services/sharedService'
import DocumentResultCard from '../components/DocumentResultCard'
import ChatAnswer, { FollowUpQuestions } from '../components/ChatAnswer'
import PaperHandoff from '../components/PaperHandoff'
import PaperSelectionBar from '../components/PaperSelectionBar'
import ErrorBoundary from '../components/ErrorBoundary'
import { MicButton, VoiceOrb, VoiceRecordingStrip } from '../components/VoiceInput'
import useVoiceInput from '../hooks/useVoiceInput'
import Snowfall from '../components/snow/Snowfall'

const EXAMPLE_PROMPTS = [
  'Machine learning in healthcare',
  'Fake news detection benchmarks',
  'Robustness of clinical ML models',
]



function renderInlineEmphasis(text) {
  const parts = String(text).split(/(\*\*[^*]+\*\*|__[^_]+__)/g)

  return parts.map((part, index) => {
    const isMarkdownBold =
      (part.startsWith('**') && part.endsWith('**')) ||
      (part.startsWith('__') && part.endsWith('__'))

    if (isMarkdownBold) {
      return (
        <strong key={`emphasis-${index}`} className="font-bold text-slate-900">
          {part.slice(2, -2)}
        </strong>
      )
    }

    return <span key={`text-${index}`}>{part}</span>
  })
}

function isPassageHeading(line) {
  const text = line.trim()

  if (!text || text.length > 100) return false
  if (/^(?:[•●▪◦‣*-]|\(?\d{1,2}[.)])\s+/.test(text)) return false
  if (/[.!?;]$/.test(text)) return false

  // Explicit numbered headings, e.g. "2.1 Dataset" or "3 Results".
  if (/^\d+(?:\.\d+)*\.?\s+[A-Z]/.test(text)) return true

  // Common academic section/subsection labels.
  if (/^(abstract|introduction|background|related work|literature review|materials and methods|material and methods|methods|methodology|experimental setup|dataset|data collection|results|discussion|key findings|limitations|future work|conclusion|conclusions|references|acknowledgements|acknowledgments)(\s|:|$)/i.test(text)) {
    return true
  }

  // Short title-like lines are likely headings in extracted PDF text.
  const words = text.split(/\s+/)
  const titleCaseWords = words.filter((word) =>
    /^[A-Z][A-Za-z0-9'’()/+-]*$/.test(word) ||
    /^(of|and|in|for|to|with|on|by|from|the|a|an)$/i.test(word)
  )

  return (
    words.length <= 9 &&
    titleCaseWords.length / words.length >= 0.75 &&
    !/[,]/.test(text)
  )
}

function getBulletContent(line) {
  const match = line.match(
    /^\s*(?:[•●▪◦‣]|[-–—]|\(?\d{1,2}[.)])\s+(.+)$/
  )

  return match ? match[1].trim() : null
}

function FormattedPassage({ content }) {
  if (typeof content !== 'string' || !content.trim()) return null

  const lines = content.replace(/\r\n?/g, '\n').split('\n')
  const blocks = []
  let paragraphLines = []

  const flushParagraph = () => {
    if (!paragraphLines.length) return

    const paragraph = paragraphLines
      .map((line) => line.trim())
      .filter(Boolean)
      .join(' ')

    if (paragraph) {
      blocks.push({ type: 'paragraph', text: paragraph })
    }

    paragraphLines = []
  }

  lines.forEach((rawLine) => {
    const line = rawLine.trim()

    if (!line) {
      flushParagraph()
      return
    }

    const bulletContent = getBulletContent(line)

    if (bulletContent !== null) {
      flushParagraph()
      blocks.push({ type: 'bullet', text: bulletContent })
      return
    }

    if (isPassageHeading(line)) {
      flushParagraph()
      blocks.push({ type: 'heading', text: line })
      return
    }

    paragraphLines.push(line)
  })

  flushParagraph()

  return (
    <div className="space-y-4 text-[15px] leading-8 text-slate-700">
      {blocks.map((block, index) => {
        if (block.type === 'heading') {
          return (
            <h5
              key={`heading-${index}`}
              className="pt-1 text-base font-bold leading-7 text-slate-900"
            >
              {renderInlineEmphasis(block.text)}
            </h5>
          )
        }

        if (block.type === 'bullet') {
          return (
            <div
              key={`bullet-${index}`}
              className="flex items-start gap-3 pl-1 text-[15px] font-semibold leading-7 text-slate-800"
            >
              <span
                aria-hidden="true"
                className="mt-[11px] h-1.5 w-1.5 shrink-0 rounded-full bg-slate-900"
              />
              <p className="min-w-0 flex-1">
                {renderInlineEmphasis(block.text)}
              </p>
            </div>
          )
        }

        return (
          <p key={`paragraph-${index}`} className="text-justify leading-8">
            {renderInlineEmphasis(block.text)}
          </p>
        )
      })}
    </div>
  )
}



function renderPassageBlock(block, index) {
  const text = typeof block?.text === 'string' ? block.text.trim() : ''
  if (!text) return null

  switch (block.type) {
    case 'heading':
      return (
        <h5
          key={`structured-heading-${index}`}
          className="mt-5 first:mt-0 border-l-2 border-slate-300 pl-3 text-base font-bold leading-7 text-slate-900"
        >
          {renderInlineEmphasis(text)}
        </h5>
      )

    case 'list_item': {
      const markerMatch = text.match(/^(?:[•●▪◦‣▪*-]|\(?\d{1,3}[.)]|[a-zA-Z][.)])\s+/)
      const itemText = markerMatch ? text.slice(markerMatch[0].length) : text
      return (
        <div
          key={`structured-list-${index}`}
          className="flex items-start gap-3 py-1 pl-2 text-[15px] leading-7 text-slate-700"
        >
          <span
            aria-hidden="true"
            className="mt-3 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-900"
          />
          <p className="min-w-0 flex-1">{renderInlineEmphasis(itemText)}</p>
        </div>
      )
    }

    case 'metadata':
      return (
        <aside
          key={`structured-metadata-${index}`}
          className="my-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-6 text-slate-500"
        >
          {renderInlineEmphasis(text)}
        </aside>
      )

    case 'paragraph':
    default:
      return (
        <p
          key={`structured-paragraph-${index}`}
          className="text-[15px] leading-8 text-slate-700"
        >
          {renderInlineEmphasis(text)}
        </p>
      )
  }
}

function PassageDisplay({ passage, expanded, onToggle }) {
  const blocks = Array.isArray(passage.blocks)
    ? passage.blocks.filter((block) => block && typeof block.text === 'string' && block.text.trim())
    : []

  const hasStructuredBlocks = blocks.length > 0

  return (
    <div>
      <div className={expanded ? '' : 'relative max-h-[440px] overflow-hidden'}>
        {hasStructuredBlocks ? (
          <div className="space-y-3">
            {blocks.map((block, index) => renderPassageBlock(block, index))}
          </div>
        ) : (
          <FormattedPassage content={passage.content} />
        )}
        {!expanded && (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t from-white via-white/95 to-transparent" />
        )}
      </div>

      {(hasStructuredBlocks || (passage.content || '').length > 1400) && (
        <button
          type="button"
          onClick={onToggle}
          className="mt-3 inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 hover:text-slate-900"
        >
          {expanded ? (
            <>
              <ChevronUp size={16} />
              Show less
            </>
          ) : (
            <>
              <ChevronDown size={16} />
              Read full passage
            </>
          )}
        </button>
      )}
    </div>
  )
}

// Questions allowed in one chat. Keep in step with MAX_ENTRIES_PER_SESSION
// in backend/database/research_session_repository.py (the server enforces it).
const MAX_QUESTIONS_PER_CHAT = 10

let turnCounter = 0

// One question in the chat thread and the answer to it.
// status: loading | done | stopped | error
function makeTurn(fields) {
  turnCounter += 1
  return {
    key: `turn-${turnCounter}`,
    entryId: null,
    query: '',
    // How the server read the question: what it searched and with which
    // filters (null for chats saved before follow-ups were understood).
    interpretation: null,
    // A short reply instead of a search (greetings, help, unclear messages).
    reply: null,
    // The written answer above the papers (see ChatAnswer for its states).
    answer: null,
    results: [],
    relevantTables: [],
    summaryPending: {},
    status: 'done',
    error: '',
    ...fields,
  }
}

// Under the question: how it was understood, when that differs from the
// words typed, with a way back to a literal search.
function InterpretationNote({ turn, onSearchExact }) {
  const interpretation = turn.interpretation
  if (interpretation?.kind === 'papers') {
    // Answered from papers already on screen: say which, and offer a library search instead.
    return (
      <div className="-mt-4 flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-xs text-slate-500">
        <FileText size={12} aria-hidden="true" />
        <span>
          About <span className="font-medium text-slate-700">{describePaperRefs(interpretation.papers)}</span>, no new search
        </span>
        {onSearchExact && (
          <button
            type="button"
            onClick={() => onSearchExact(turn.query)}
            className="rounded-md px-1.5 py-0.5 font-medium text-slate-600 underline-offset-2 transition hover:bg-slate-100 hover:text-slate-900 hover:underline"
          >
            Search the library instead
          </button>
        )}
      </div>
    )
  }
  if (!interpretation || interpretation.kind !== 'search') return null
  const filters = describeFilters(interpretation.filters)
  if (!interpretation.rewritten && !filters) return null
  return (
    <div className="-mt-4 flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-xs text-slate-500">
      <Search size={12} aria-hidden="true" />
      <span>
        Searched for <span className="font-medium text-slate-700">“{interpretation.query}”</span>
        {filters && <span> · {filters}</span>}
      </span>
      {onSearchExact && interpretation.method !== 'literal' && (
        <button
          type="button"
          onClick={() => onSearchExact(turn.query)}
          className="rounded-md px-1.5 py-0.5 font-medium text-slate-600 underline-offset-2 transition hover:bg-slate-100 hover:text-slate-900 hover:underline"
        >
          Use my exact words
        </button>
      )}
    </div>
  )
}

// The answer saved with a question, or an offer to write one (canWrite:
// the viewer owns the chat). Null when there is nothing to show.
function answerFromSnapshot(snapshot, canWrite) {
  const saved = snapshot?.answer
  if (saved?.text) {
    return {
      status: 'done',
      text: saved.text,
      citations: saved.citations || [],
      followUps: saved.follow_ups || [],
      truncated: saved.status === 'truncated',
    }
  }
  return canWrite && Array.isArray(snapshot?.results) && snapshot.results.length ? { status: 'idle' } : null
}

// Three bouncing dots while the agent works, like other chat assistants.
function ThinkingDots({ label }) {
  return (
    <div role="status" aria-label={label} className="flex h-6 items-center gap-1 pl-1">
      {[0, 1, 2].map((index) => (
        <span key={index} aria-hidden="true" className="thinking-dot h-1.5 w-1.5 rounded-full bg-slate-500" />
      ))}
      <span className="sr-only">{label}</span>
    </div>
  )
}

// One question and its results. Filter and sort are per question, so
// changing them on an earlier answer leaves the others alone.
// handoffProjects: the signed-in user's projects, for the "Find gaps" / "Add to project"
// buttons on each card (null hides them, e.g. for guests and shared chats).
// selectedIds / onToggleSelect: the papers picked for a project, across the
// whole chat (no onToggleSelect hides the checkboxes).
function SearchTurn({
  turn, onSearchExact, onFollowUp, onWriteAnswer, busy = false, handoffProjects = null,
  selectedIds = null, onToggleSelect = null, onSelectAll = null,
}) {
  const { query, results, relevantTables, summaryPending, summaryNotice, status, error, reply, answer } = turn
  const [flashRank, setFlashRank] = useState(null)
  const { isAdmin } = useAuth()

  // A citation [n] jumps to paper card #n (shown even if a source filter hid it).
  const showCitedPaper = (rank) => {
    setSourceFilter('all')
    setFlashRank(rank)
    requestAnimationFrame(() => {
      document.getElementById(`${turn.key}-paper-${rank}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    })
    window.setTimeout(() => setFlashRank((current) => (current === rank ? null : current)), 1600)
  }
  const searchQuery = searchedFor(turn)
  const aboutShownPapers = turn.interpretation?.kind === 'papers'
  const filterText = describeFilters(turn.interpretation?.filters)
  const [sourceFilter, setSourceFilter] = useState('all')
  const [sortBy, setSortBy] = useState('relevance')

  const queryTerms = useMemo(() => getQueryTerms(searchQuery), [searchQuery])

  const sourceCounts = useMemo(() => {
    const counts = new Map()
    results.forEach((paper) => {
      if (paper.source_name) counts.set(paper.source_name, (counts.get(paper.source_name) || 0) + 1)
    })
    return [...counts.entries()]
  }, [results])

  const rankedResults = useMemo(() => {
    const maxScore = Math.max(0, ...results.map((paper) => Number(paper.document_relevance_score) || 0))
    return results.map((paper, index) => ({
      paper,
      rank: cardNumber(paper, index),
      relevance: maxScore > 0 ? (Number(paper.document_relevance_score) || 0) / maxScore : undefined,
      time: new Date(paper.published_date).getTime(),
    }))
  }, [results])

  const visibleResults = useMemo(() => {
    const filtered = sourceFilter === 'all'
      ? rankedResults
      : rankedResults.filter((item) => item.paper.source_name === sourceFilter)
    if (sortBy === 'relevance') return filtered
    const direction = sortBy === 'newest' ? -1 : 1
    return [...filtered].sort((a, b) => {
      const aMissing = Number.isNaN(a.time)
      const bMissing = Number.isNaN(b.time)
      if (aMissing || bMissing) return aMissing - bMissing
      return (a.time - b.time) * direction
    })
  }, [rankedResults, sourceFilter, sortBy])

  const hasResults = results.length > 0

  return (
    <article data-turn={turn.key} className="scroll-mt-6 space-y-6">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-slate-100 px-4 py-2.5 text-[15px] leading-6 text-slate-900">
          {query}
        </div>
      </div>

      {status === 'done' && <InterpretationNote turn={turn} onSearchExact={onSearchExact} />}

      {status === 'done' && hasResults && answer && (
        <ChatAnswer
          answer={answer}
          papers={results}
          onCite={showCitedPaper}
          onWrite={onWriteAnswer}
        />
      )}

      {status === 'loading' && (
        <ThinkingDots label="Searching documents" />
      )}

      {status === 'stopped' && (
        <div className="flex items-center gap-2 text-sm text-slate-500">
          <span className="h-2 w-2 rounded-[2px] bg-slate-400" aria-hidden="true" />
          Search stopped.
        </div>
      )}

      {status === 'error' && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-600">
          {error}
        </div>
      )}

      {status === 'done' && hasResults && (
        <ErrorBoundary>
          <section className="space-y-4">
            <div className="border-b border-slate-200 pb-3">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="text-lg font-semibold text-slate-900">
                    {aboutShownPapers ? 'Papers discussed' : 'Matching Documents'}
                  </h2>
                  <p className="mt-0.5 truncate text-xs text-slate-500">
                    {aboutShownPapers
                      ? 'Passages matched to'
                      : sortBy === 'relevance' ? 'Ranked by relevance to' : 'Sorted by publication date for'}{' '}
                    <span className="font-medium text-slate-700">“{searchQuery}”</span>
                    {filterText && <span> · {filterText}</span>}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                {onSelectAll && (() => {
                  const shown = visibleResults.map(({ paper }) => paper)
                  const allPicked = shown.length > 0 && shown.every((paper) => selectedIds?.has(paper.document_id))
                  return (
                    <button
                      type="button"
                      onClick={() => onSelectAll(shown, !allPicked)}
                      className="text-xs font-medium text-indigo-700 underline-offset-2 hover:underline"
                    >
                      {allPicked ? 'Unselect all' : `Select all ${shown.length}`}
                    </button>
                  )
                })()}
                <label className="flex items-center gap-2 text-xs font-medium text-slate-500">
                  <ArrowDownUp size={13} />
                  <select
                    value={sortBy}
                    onChange={(e) => setSortBy(e.target.value)}
                    className="rounded-lg border border-slate-200 bg-white py-1.5 pl-2 pr-7 text-xs font-medium text-slate-700 outline-none transition focus:border-slate-400"
                  >
                    <option value="relevance">Most relevant</option>
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                  </select>
                </label>
                </div>
              </div>

              {sourceCounts.length > 1 && (
                <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by source">
                  {[['all', results.length], ...sourceCounts].map(([source, count]) => {
                    const active = sourceFilter === source
                    return (
                      <button
                        key={source}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setSourceFilter(source)}
                        className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                          active
                            ? 'border-slate-900 bg-slate-900 text-slate-50'
                            : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900'
                        }`}
                      >
                        {source === 'all' ? 'All sources' : source}
                        <span className={`ml-1.5 tabular-nums ${active ? 'text-slate-400' : 'text-slate-400'}`}>{count}</span>
                      </button>
                    )
                  })}
                </div>
              )}
            </div>

            {summaryNotice && (
              <p role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
                {summaryNotice}
              </p>
            )}

            <div className="space-y-4">
              {visibleResults.map(({ paper, rank, relevance }, index) => (
                <div
                  key={paper.document_id}
                  id={`${turn.key}-paper-${rank}`}
                  className={`animate-result-enter scroll-mt-24 rounded-2xl transition-shadow duration-500 ${
                    flashRank === rank ? 'ring-2 ring-slate-400 ring-offset-2' : ''
                  }`}
                  style={{ animationDelay: `${Math.min(index, 8) * 60}ms` }}
                >
                  <DocumentResultCard
                    paper={paper}
                    tables={relevantTables}
                    summaryLoading={Boolean(summaryPending[paper.document_id])}
                    rank={rank}
                    relevance={relevance}
                    terms={queryTerms}
                    actions={handoffProjects ? <PaperHandoff paper={paper} projects={handoffProjects} /> : null}
                    selected={Boolean(selectedIds?.has(paper.document_id))}
                    onToggleSelect={onToggleSelect && paper.document_id ? () => onToggleSelect(paper) : null}
                  />
                </div>
              ))}
            </div>
          </section>
        </ErrorBoundary>
      )}

      {status === 'done' && hasResults && (
        <FollowUpQuestions answer={answer} onFollowUp={onFollowUp} disabled={busy} />
      )}

      {status === 'done' && reply && (
        <p className="max-w-[85%] text-[15px] leading-7 text-slate-800">{reply}</p>
      )}

      {status === 'done' && !hasResults && !reply && (
        <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-10 text-center">
          <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-slate-100 text-slate-400">
            <Search size={20} />
          </div>
          <p className="text-sm font-medium text-slate-700">
            {filterText ? 'No matching documents found' : 'No paper in your library covers this topic'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {filterText
              ? `Nothing in your library matches this for ${filterText}. Try a wider range, e.g. "any year".`
              : 'None of its papers is about this. Try other words for the topic in a follow-up question below.'}
          </p>
          {isAdmin && !filterText && searchQuery && (
            <Link
              to={`/admin/discovery?q=${encodeURIComponent(searchQuery)}`}
              className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              <Search size={14} />
              Find papers on this topic in Discovery
            </Link>
          )}
        </div>
      )}
    </article>
  )
}

// Version of the per-paper research brief (backend search/research_brief.py
// BRIEF_VERSION). Saved chats holding an older AI summary are regenerated
// once when opened; the new one is saved back into the chat.
const SUMMARY_BRIEF_VERSION = 2

function isCurrentSummary(summary) {
  if (!summary) return false
  if (summary.brief) return (summary.brief.version || 1) >= SUMMARY_BRIEF_VERSION
  // Old free-text AI summaries are upgraded; fallbacks are not retried.
  return summary.status !== 'generated'
}

// sharedToken: show a shared chat read-only (public link, no composer);
// onSharedLoaded({ title, shared_at }) reports what was opened.
export default function UserSearch({ sessionId = null, instanceKey = null, sharedToken = null, onSharedLoaded }) {
  const [query, setQuery] = useState('')

  // The chat thread: one turn per question, oldest first.
  const [turns, setTurns] = useState([])
  const [loading, setLoading] = useState(false)
  // Set when the server says this chat already holds the maximum questions.
  const [chatFull, setChatFull] = useState(false)
  const [scrollTarget, setScrollTarget] = useState(null)
  // Visible height of the conversation area: the newest question gets at
  // least this much room, so it can scroll to the top (like ChatGPT) and its
  // results fill in below without the view jumping.
  const [viewportHeight, setViewportHeight] = useState(0)

  const searchRunRef = useRef(0)
  const aliveRef = useRef(true)
  const formRef = useRef(null)
  const inputRef = useRef(null)
  const searchBarRef = useRef(null) // the seasonal snow settles on its top edge

  // Voice prompts: the transcript is added to whatever is already typed and
  // left in the box to review; it is never searched automatically.
  const voice = useVoiceInput({
    onText: (text) => {
      setQuery((current) => (current.trim() ? `${current.trimEnd()} ${text}` : text))
      requestAnimationFrame(() => {
        const input = inputRef.current
        if (!input) return
        input.focus()
        input.setSelectionRange(input.value.length, input.value.length)
      })
    },
  })
  const scrollRef = useRef(null)
  const contentRef = useRef(null)
  // Shows the jump-to-bottom button when the reader is far from the end.
  const [showJumpToBottom, setShowJumpToBottom] = useState(false)

  // Saved sessions (Recents). A session id in the URL means "open it";
  // activeSessionRef is the chat that follow-up questions are added to.
  const navigate = useNavigate()
  const { refreshRecents, setOpenChatTitle, projects, createProject } = useOutletContext() || {}
  const { user } = useAuth()
  const [openingSession, setOpeningSession] = useState(Boolean(sessionId || sharedToken))
  const [openError, setOpenError] = useState('')
  const activeSessionRef = useRef(null)

  // Papers picked (checkboxes) to take to a research project, in the order
  // picked; they may come from any question of this chat.
  const [selectedPapers, setSelectedPapers] = useState([])
  const selectedIds = useMemo(() => new Set(selectedPapers.map((paper) => paper.document_id)), [selectedPapers])
  const canSelect = Boolean(user && !sharedToken && createProject)
  const togglePaper = (paper) => setSelectedPapers((picked) => (
    picked.some((item) => item.document_id === paper.document_id)
      ? picked.filter((item) => item.document_id !== paper.document_id)
      : [...picked, paper]
  ))
  const selectPapers = (papers, select) => setSelectedPapers((picked) => {
    const ids = new Set(papers.map((paper) => paper.document_id))
    if (!select) return picked.filter((item) => !ids.has(item.document_id))
    const have = new Set(picked.map((item) => item.document_id))
    return [...picked, ...papers.filter((paper) => paper.document_id && !have.has(paper.document_id))]
  })

  // Answers being written, by turn key, so Stop and leaving the page can end them.
  const answerControllersRef = useRef(new Map())

  useEffect(() => {
    aliveRef.current = true
    const controllers = answerControllersRef.current
    return () => {
      aliveRef.current = false
      controllers.forEach((controller) => controller.abort())
    }
  }, [])

  const updateTurn = (key, change) => {
    setTurns((prev) => prev.map((turn) => (turn.key === key ? change(turn) : turn)))
  }

  // Write (stream) the answer for a saved question from its papers.
  const startAnswer = async (turn) => {
    if (!turn.entryId || !turn.results?.length) return
    answerControllersRef.current.get(turn.key)?.abort()
    const controller = new AbortController()
    answerControllersRef.current.set(turn.key, controller)
    updateTurn(turn.key, (current) => ({ ...current, answer: { status: 'streaming', text: '' } }))

    try {
      const final = await streamAnswer(turn.entryId, {
        signal: controller.signal,
        onToken: (text) => {
          if (!aliveRef.current) return
          updateTurn(turn.key, (current) => ({
            ...current,
            answer: { ...current.answer, text: `${current.answer?.text || ''}${text}` },
          }))
        },
      })
      if (!aliveRef.current) return
      updateTurn(turn.key, (current) => ({
        ...current,
        answer: {
          status: 'done',
          text: final.text || '',
          citations: final.citations || [],
          followUps: final.follow_ups || [],
          truncated: final.status === 'truncated',
        },
      }))
    } catch (err) {
      if (!aliveRef.current) return
      if (err.name === 'AbortError') {
        // Stopped: keep what was written so far.
        updateTurn(turn.key, (current) => ({
          ...current,
          answer: current.answer?.text ? { ...current.answer, status: 'done', truncated: true } : { status: 'idle' },
        }))
        return
      }
      updateTurn(turn.key, (current) => ({
        ...current,
        answer: { status: err.code === 'ai_limit' ? 'unavailable' : 'error', message: err.message },
      }))
    } finally {
      if (answerControllersRef.current.get(turn.key) === controller) answerControllersRef.current.delete(turn.key)
    }
  }

  // Fetch the summaries a turn is missing, three at a time, and store each
  // one in the saved entry as well (entryId). Keeps going while later
  // questions run; stops only when the page is left.
  const fetchSummariesProgressively = async (turn) => {
    const pendingDocs = turn.results.filter((doc) => doc?.document_id && !isCurrentSummary(doc.summary))
    if (pendingDocs.length === 0) return

    updateTurn(turn.key, (current) => ({
      ...current,
      summaryPending: Object.fromEntries(pendingDocs.map((doc) => [doc.document_id, true])),
    }))

    let nextIndex = 0
    let limitReached = false
    const worker = async () => {
      while (nextIndex < pendingDocs.length && !limitReached) {
        if (!aliveRef.current) return

        const docId = pendingDocs[nextIndex].document_id
        nextIndex += 1

        let summary = null
        try {
          summary = await getDocumentSummary(searchedFor(turn), docId, turn.entryId)
        } catch (err) {
          if (err.code === 'ai_limit') {
            // The other papers would be refused too: stop and say why.
            limitReached = true
            if (!aliveRef.current) return
            updateTurn(turn.key, (current) => ({ ...current, summaryPending: {}, summaryNotice: err.message }))
            return
          }
          // Leave the summary empty (card shows its fallback once the
          // skeleton clears); retrieval results are unaffected.
        }

        if (!aliveRef.current) return

        updateTurn(turn.key, (current) => {
          const nextPending = { ...current.summaryPending }
          delete nextPending[docId]
          return {
            ...current,
            summaryPending: nextPending,
            results: summary
              ? current.results.map((paper) =>
                  paper.document_id === docId ? { ...paper, summary } : paper
                )
              : current.results,
          }
        })
      }
    }

    await Promise.all(
      Array.from({ length: Math.min(3, pendingDocs.length) }, worker)
    )
  }

  // Open a shared chat (public link): shown as it was shared. Summaries that
  // never finished are fetched for display only; nothing is saved.
  useEffect(() => {
    if (!sharedToken) return undefined
    let cancelled = false
    getSharedChat(sharedToken)
      .then(async (chat) => {
        if (cancelled) return
        const loaded = (chat.entries || []).map((entry) => {
          const snapshot = entry.result_snapshot || {}
          return makeTurn({
            query: entry.query,
            interpretation: snapshot.interpretation || null,
            answer: answerFromSnapshot(snapshot, false),
            results: Array.isArray(snapshot.results) ? snapshot.results : [],
            relevantTables: snapshot.relevant_tables || [],
          })
        })
        onSharedLoaded?.({ title: chat.title, shared_at: chat.shared_at })
        setTurns(loaded)
        if (loaded.length) setScrollTarget({ key: loaded[0].key, smooth: false })
        setOpeningSession(false)
        for (const turn of loaded) {
          if (cancelled || !aliveRef.current) return
          await fetchSummariesProgressively(turn)
        }
      })
      .catch((err) => {
        if (cancelled) return
        setOpenError(err.message || 'Could not open this shared chat.')
        setOpeningSession(false)
      })
    return () => {
      cancelled = true
    }
  }, [sharedToken]) // eslint-disable-line react-hooks/exhaustive-deps -- loads once per link

  // Open a saved session (mount with a session id in the URL). Every
  // question is shown exactly as saved; summaries that never finished are
  // fetched now (newest question first) and saved into the session too.
  useEffect(() => {
    if (!sessionId) return undefined
    let cancelled = false

    getActivity(sessionId)
      .then(async (session) => {
        if (cancelled) return
        const loaded = (session.entries || []).map((entry) => {
          const snapshot = entry.result_snapshot || {}
          return makeTurn({
            entryId: entry.id,
            query: entry.query,
            interpretation: snapshot.interpretation || null,
            answer: answerFromSnapshot(snapshot, true),
            results: Array.isArray(snapshot.results) ? snapshot.results : [],
            relevantTables: snapshot.relevant_tables || [],
          })
        })
        activeSessionRef.current = session.id
        if (session.title) setOpenChatTitle?.({ id: session.id, title: session.title })
        setTurns(loaded)
        setChatFull(loaded.length >= MAX_QUESTIONS_PER_CHAT)
        if (loaded.length) setScrollTarget({ key: loaded[loaded.length - 1].key, smooth: false })
        setOpeningSession(false)

        for (const turn of [...loaded].reverse()) {
          if (cancelled || !aliveRef.current) return
          await fetchSummariesProgressively(turn)
        }
      })
      .catch((err) => {
        if (cancelled) return
        setOpenError(err.message || 'Could not open this research session.')
        setOpeningSession(false)
      })

    return () => {
      cancelled = true
    }
    // Runs once per mounted session: SearchWorkspace remounts this page for
    // every different session, so later renders must not reload it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  const answering = turns.some((turn) => turn.answer?.status === 'streaming')
  const questionsUsed = turns.filter((turn) => turn.status !== 'error' && !turn.reply).length
  const atLimit = chatFull || questionsUsed >= MAX_QUESTIONS_PER_CHAT

  const handleSearch = async (e) => {
    e.preventDefault()

    const searchQueryText = query.trim()
    if (!searchQueryText || loading) return
    const literal = literalNextRef.current
    literalNextRef.current = false
    if (atLimit) {
      // This chat is full: ask the question in a new chat instead.
      navigate('/', { state: { autoQuery: searchQueryText } })
      return
    }

    const runId = searchRunRef.current + 1
    searchRunRef.current = runId

    const turn = makeTurn({ query: searchQueryText, status: 'loading' })
    setTurns((prev) => [...prev, turn])
    setScrollTarget({ key: turn.key, smooth: true })
    setQuery('')
    setLoading(true)

    try {
      // Fast first paint: retrieval results render promptly while
      // per-document summaries are fetched progressively afterwards.
      const data = await searchKnowledgeBase(searchQueryText, {
        includeSummaries: false,
        sessionId: activeSessionRef.current,
        literal,
      })

      // The backend saved the question (even if Stop was pressed meanwhile).
      // A new chat moves to its URL without remounting (see SearchWorkspace).
      if (aliveRef.current && data.session_id) {
        if (data.session_id !== activeSessionRef.current) {
          activeSessionRef.current = data.session_id
          navigate(`/research/${data.session_id}`, {
            replace: true,
            state: { searchInstanceKey: instanceKey },
          })
        }
        refreshRecents?.()
      }

      if (searchRunRef.current !== runId) return

      const answered = {
        ...turn,
        status: 'done',
        entryId: data.entry_id || null,
        interpretation: data.interpretation || null,
        reply: data.reply || null,
        results: data.results || [],
        relevantTables: data.relevant_tables || [],
      }
      updateTurn(turn.key, () => answered)
      setLoading(false)

      // The written answer streams in above the papers once they are shown.
      if (answered.entryId && answered.results.length) void startAnswer(answered)

      void fetchSummariesProgressively(answered).then(() => {
        // A new chat's model-written title is ready by now; pick it up.
        if (data.entry_count === 1 && aliveRef.current) refreshRecents?.()
      })
    } catch (err) {
      if (err.code === 'session_full') setChatFull(true)
      if (searchRunRef.current === runId) {
        updateTurn(turn.key, (current) => ({
          ...current,
          status: 'error',
          error: err.message || 'Something went wrong.',
        }))
      }
    } finally {
      if (searchRunRef.current === runId) {
        setLoading(false)
      }
    }
  }

  // Example prompts reuse the existing submit path: the query is committed
  // synchronously, then the form is submitted so handleSearch runs unchanged.
  const runExamplePrompt = (prompt) => {
    if (loading) return
    flushSync(() => setQuery(prompt))
    formRef.current?.requestSubmit()
  }

  // "Use my exact words": ask the same question again, searched literally.
  const literalNextRef = useRef(false)
  const searchExactWords = (text) => {
    if (loading || !text) return
    literalNextRef.current = true
    runExamplePrompt(text)
  }

  // A question asked in a full chat arrives here (new chat) to run first.
  // The history state is cleared so a reload does not ask it again; keeping
  // searchInstanceKey stops SearchWorkspace from remounting this page.
  const location = useLocation()
  const autoQueryRanRef = useRef(false)
  useEffect(() => {
    const autoQuery = location.state?.autoQuery
    if (!autoQuery || sessionId || autoQueryRanRef.current) return
    autoQueryRanRef.current = true
    navigate(location.pathname, { replace: true, state: { searchInstanceKey: instanceKey } })
    runExamplePrompt(autoQuery)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Stop an in-flight search. Bumping the run id makes handleSearch ignore
  // the response when it arrives. The input stays empty: the stopped question
  // is still shown above, and is not put back in the search bar.
  const stopSearch = (event) => {
    // Without this the click's default action could submit the form again:
    // the Stop button is replaced by the submit button during the click.
    event?.preventDefault()
    searchRunRef.current += 1
    setLoading(false)
    answerControllersRef.current.forEach((controller) => controller.abort())
    setTurns((prev) =>
      prev.map((turn) => (turn.status === 'loading' ? { ...turn, status: 'stopped' } : turn))
    )
    requestAnimationFrame(() => inputRef.current?.focus())
  }

  // "/" or Ctrl/Cmd+K focuses the query bar from anywhere on the page.
  useEffect(() => {
    function handleKeyDown(event) {
      const target = event.target
      const isTyping =
        target instanceof HTMLElement &&
        (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
      const isShortcut =
        ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') ||
        (event.key === '/' && !isTyping)
      if (!isShortcut) return
      event.preventDefault()
      inputRef.current?.focus()
      inputRef.current?.select()
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

  // Bring a newly asked question (or the latest one of an opened chat) to
  // the top of the conversation area.
  useEffect(() => {
    if (!scrollTarget) return
    const scroller = scrollRef.current
    const element = scroller?.querySelector(`[data-turn="${scrollTarget.key}"]`)
    if (!scroller || !element) return
    // Scroll only the conversation area. scrollIntoView would also scroll its
    // ancestors (the page's <main>) when the question can't reach the top,
    // dragging the docked search bar up the screen.
    const offset = element.getBoundingClientRect().top - scroller.getBoundingClientRect().top
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    scroller.scrollTo({
      top: scroller.scrollTop + offset - 24,
      behavior: scrollTarget.smooth && !reduceMotion ? 'smooth' : 'auto',
    })
  }, [scrollTarget])

  const isCompact = turns.length > 0 || openingSession || Boolean(openError)

  // Track the distance to the end of the conversation: on scroll, and when
  // the content grows or shrinks (results, summaries or expanded cards).
  useEffect(() => {
    const scroller = scrollRef.current
    const content = contentRef.current
    if (!scroller || !content) return undefined

    const update = () => {
      const distance = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
      setShowJumpToBottom(distance > 240)
      setViewportHeight(scroller.clientHeight)
    }

    scroller.addEventListener('scroll', update, { passive: true })
    const observer = new ResizeObserver(update)
    observer.observe(content)
    observer.observe(scroller)
    return () => {
      scroller.removeEventListener('scroll', update)
      observer.disconnect()
    }
  }, [])

  const jumpToBottom = () => {
    const scroller = scrollRef.current
    if (!scroller) return
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: reduceMotion ? 'auto' : 'smooth' })
  }

  // Search composer: rendered in the scroll area on the landing view and
  // docked below the scroll area (outside it) once a search has run.
  // ChatGPT-style notice above the search bar once the chat is full; the bar
  // stays usable and sends its question to a new chat.
  const limitNotice = atLimit && isCompact && (
    <div role="status" className="mb-3 flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="text-[15px] font-semibold text-slate-900">Chat limit reached</p>
        <p className="mt-1 text-sm leading-6 text-slate-600">
          This chat has used all {MAX_QUESTIONS_PER_CHAT} questions. Start a new chat to keep researching, or ask
          below and your question opens in a new chat. This conversation stays saved in Recents.
        </p>
      </div>
      <button
        type="button"
        onClick={() => navigate('/')}
        className="inline-flex shrink-0 items-center gap-1.5 self-start rounded-full border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-900 transition hover:bg-slate-50 sm:self-auto"
      >
        <Plus size={16} />
        New chat
      </button>
    </div>
  )

  const composer = (
    <>
      {limitNotice}
      <form
        ref={formRef}
        onSubmit={handleSearch}
        className={isCompact ? 'relative' : 'relative mx-auto w-full max-w-3xl'}
      >
        {voice.active && (
          // In a chat the orb floats over the conversation, like ChatGPT;
          // on the landing page it takes its own space above the bar.
          <VoiceOrb voice={voice} className={isCompact ? 'absolute inset-x-0 bottom-full z-10 mb-6' : 'mb-6'} />
        )}
        <div ref={searchBarRef} className="flex w-full min-w-0 items-center gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-[0_1px_2px_rgba(15,23,42,0.04),0_8px_24px_-12px_rgba(15,23,42,0.12)] transition-colors focus-within:border-slate-300">
          <Sparkles className="ml-3 shrink-0 text-slate-400" size={20} aria-hidden="true" />

          {voice.active ? (
            <VoiceRecordingStrip voice={voice} />
          ) : (
          <>
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') e.currentTarget.blur() }}
            placeholder={atLimit && isCompact ? 'Ask in a new chat...' : isCompact ? 'Ask a follow-up research question...' : 'Ask a research question, topic or concept...'}
            aria-label="Research query"
            className="min-w-0 flex-1 bg-transparent py-3 text-[15px] text-slate-800 outline-none placeholder:text-slate-400"
          />

          {!query && (
            <kbd className="hidden shrink-0 rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-sans text-[11px] font-medium text-slate-400 sm:inline">
              Ctrl K
            </kbd>
          )}

          <MicButton voice={voice} disabled={loading} />

          {loading || answering ? (
            <button
              key="stop"
              type="button"
              onClick={stopSearch}
              aria-label="Stop searching"
              title="Stop searching"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-700 transition hover:bg-slate-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
            >
              <span className="relative flex h-[18px] w-[18px] items-center justify-center" aria-hidden="true">
                <span className="absolute inset-0 animate-spin rounded-full border-2 border-slate-300 border-t-slate-500" />
                <span className="h-[7px] w-[7px] rounded-[2px] bg-slate-700" />
              </span>
            </button>
          ) : !query.trim() && voice.supported ? (
            // At rest (nothing typed) the send arrow becomes a voice button,
            // like ChatGPT and Gemini; it turns back into the arrow as you type.
            <button
              key="voice"
              type="button"
              onClick={voice.start}
              aria-label="Ask with your voice"
              title="Use voice"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-900 text-slate-50 transition hover:bg-slate-700 active:scale-[0.95] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
            >
              <AudioLines size={18} strokeWidth={2.25} />
            </button>
          ) : (
            <button
              key="submit"
              type="submit"
              disabled={!query.trim()}
              aria-label="Run research query"
              title="Research"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-900 transition hover:bg-slate-200 active:scale-[0.95] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400"
            >
              <ArrowUp size={18} strokeWidth={2.25} />
            </button>
          )}
          </>
          )}
        </div>
        {voice.error && (
          <p role="alert" className="mt-2 text-center text-xs text-red-600">{voice.error}</p>
        )}
        {!user && (
          // Guests can search, but nothing is saved (like a logged-out ChatGPT).
          <p className="mt-2 text-center text-xs text-slate-500">
            You&apos;re not signed in, so this chat won&apos;t be saved.{' '}
            <Link to="/login" state={{ from: location }} className="font-semibold text-indigo-700 hover:underline">Log in</Link>
            {' '}or{' '}
            <Link to="/register" className="font-semibold text-indigo-700 hover:underline">sign up</Link>
            {' '}to keep your research in Recents.
          </p>
        )}
        {isCompact && (
          <p className="mt-2 text-center text-[11px] text-slate-400">
            Follow-up questions stay in this chat
            {questionsUsed > 0 && (
              <span className="tabular-nums"> · {questionsUsed} of {MAX_QUESTIONS_PER_CHAT} questions</span>
            )}
            . Answers come from your indexed research library.
          </p>
        )}

        {!isCompact && (
          <div className="mt-5 space-y-3">
            {/* Example prompts */}
            <div className="flex flex-wrap items-center justify-center gap-2">
              <span className="mr-1 text-xs font-medium text-slate-400">Try</span>
              {EXAMPLE_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={loading}
                  onClick={() => runExamplePrompt(prompt)}
                  className="rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}
      </form>
    </>
  )

  return (
    <div className="absolute inset-0 flex flex-col">
      <div className="relative min-h-0 flex-1">
      <div ref={scrollRef} className="h-full overflow-y-auto overscroll-contain px-4 sm:px-6 lg:px-8">
      <div ref={contentRef} className={`mx-auto max-w-5xl ${isCompact ? "pt-6 pb-8" : "pb-12"}`}>
      {/* Agent hero (landing view only) */}
      {!isCompact && (
        <div className="pt-14 pb-8 text-center sm:pt-20">
          <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">
            What would you like to research?
          </h1>
          <p className="mx-auto mt-3 max-w-2xl text-[15px] leading-7 text-slate-500">
            Discover literature, surface key passages and tables, and synthesize findings
            across your indexed research library.
          </p>
        </div>
      )}

      {/* Conversation thread: every question and its results, oldest first */}
      {isCompact && (
        <div className="space-y-12">
          {openingSession && (
            <ThinkingDots label={sharedToken ? 'Opening shared chat' : 'Opening saved research'} />
          )}

          {openError && (
            <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-600">
              {openError}
            </div>
          )}

          {turns.map((turn, index) => (
            <div
              key={turn.key}
              className={index > 0 ? 'border-t border-slate-200 pt-10' : undefined}
              style={
                // Room for the newest question to sit at the top of the view:
                // visible height minus the 24px scroll offset and the 32px
                // bottom padding, plus this wrapper's 40px top padding.
                !sharedToken && index === turns.length - 1 && viewportHeight
                  ? { minHeight: Math.max(0, viewportHeight - 56 + (index > 0 ? 40 : 0)) }
                  : undefined
              }
            >
              <SearchTurn
                turn={turn}
                onSearchExact={sharedToken ? null : searchExactWords}
                onFollowUp={sharedToken ? null : runExamplePrompt}
                onWriteAnswer={sharedToken ? null : () => startAnswer(turn)}
                busy={loading}
                handoffProjects={user && !sharedToken ? projects || [] : null}
                selectedIds={canSelect ? selectedIds : null}
                onToggleSelect={canSelect ? togglePaper : null}
                onSelectAll={canSelect ? selectPapers : null}
              />
            </div>
          ))}
        </div>
      )}

      {!isCompact && composer}

      {/* Initial state: what the agent can do */}
      {!isCompact && (
        <div className="mx-auto mt-10 grid w-full max-w-3xl gap-3 sm:grid-cols-3">
          {[
            { Icon: Search, title: 'Discover', text: 'Find the most relevant papers and passages in your library.' },
            { Icon: Table2, title: 'Extract', text: 'Surface data tables and key evidence from each document.' },
            { Icon: Layers, title: 'Synthesize', text: 'Summarize findings per paper to build your literature review.' },
          ].map(({ Icon, title, text }) => (
            <div key={title} className="rounded-2xl border border-slate-200 bg-white/70 p-4">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                <Icon size={16} />
              </div>
              <p className="mt-3 text-sm font-semibold text-slate-800">{title}</p>
              <p className="mt-1 text-xs leading-5 text-slate-500">{text}</p>
            </div>
          ))}
        </div>
      )}
      </div>
      </div>
      {/* Seasonal snow, on the home view only */}
      {!isCompact && <Snowfall surfaceRef={searchBarRef} />}
      {isCompact && (
        <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-t from-slate-50 to-slate-50/0" />
      )}
      {isCompact && (
        <button
          type="button"
          onClick={jumpToBottom}
          aria-label="Scroll to bottom"
          title="Scroll to bottom"
          tabIndex={showJumpToBottom ? 0 : -1}
          aria-hidden={!showJumpToBottom}
          className={`absolute bottom-4 left-1/2 z-10 flex h-10 w-10 -translate-x-1/2 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-600 shadow-[0_4px_16px_-4px_rgba(15,23,42,0.25)] transition duration-200 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500 ${
            showJumpToBottom ? 'translate-y-0 opacity-100' : 'pointer-events-none translate-y-2 opacity-0'
          }`}
        >
          <ArrowDown size={18} />
        </button>
      )}
      </div>

      {/* Shared chat: read-only, so an invitation instead of the composer */}
      {sharedToken && (
        <div className="shrink-0 border-t border-slate-200 bg-slate-50 px-4 py-3 sm:px-6 lg:px-8">
          <div className="mx-auto flex max-w-5xl flex-col items-center justify-between gap-3 text-center sm:flex-row sm:text-left">
            <p className="text-sm text-slate-600">
              This is a read-only copy of a shared Ideoscribe chat. Ask your own questions in a new chat.
            </p>
            <Link
              to="/"
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700"
            >
              <Plus size={16} /> Start your own research
            </Link>
          </div>
        </div>
      )}

      {/* Docked composer: sits below the scroll area, so results never show beneath it */}
      {isCompact && !sharedToken && (
        <div className="shrink-0 bg-slate-50 px-4 pt-2 pb-3 sm:px-6 sm:pb-4 lg:px-8">
          <div className="mx-auto max-w-5xl">
            {canSelect && (
              <PaperSelectionBar
                papers={selectedPapers}
                projects={projects || []}
                createProject={createProject}
                suggestedName={projectNameSuggestion(turns)}
                onRemove={togglePaper}
                onClear={() => setSelectedPapers([])}
              />
            )}
            {composer}
          </div>
        </div>
      )}
    </div>
  )
}
