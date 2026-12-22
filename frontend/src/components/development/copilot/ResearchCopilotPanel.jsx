import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertCircle,
  BookOpen,
  Bot,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  GitCompare,
  Globe,
  LoaderCircle,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  User,
  X,
} from 'lucide-react'
import WorkspaceMessageContent from '../../WorkspaceMessageContent'
import { StatusBadge } from '../ui/DevPrimitives'
import RevisionReviewPanel from './RevisionReviewPanel'
import {
  acceptCandidateRevision,
  createCandidateRevisionProposal,
  getCandidateCopilotSession,
  rejectCandidateRevision,
  resetCandidateCopilotSession,
  streamCandidateCopilotChat,
} from '../../../services/gapDevelopmentService'
import { safeExternalUrl } from '../../../utils/projectConversation'

const STAGE_LABEL = {
  hypothesis: 'Stage 1 · Hypothesis',
  solution_design: 'Stage 2 · Solution Design',
  methodology: 'Stage 3 · Methodology',
}

function CitationCard({ citation }) {
  const safeUrl = safeExternalUrl(citation.url)
  const stanceColor =
    citation.stance === 'contradicting'
      ? 'text-red-500 border-red-500/35 bg-red-500/10'
      : citation.stance === 'supporting'
        ? 'text-emerald-600 dark:text-emerald-300 border-emerald-500/35 bg-emerald-500/10'
        : 'text-cyan-700 dark:text-cyan-300 border-cyan-500/35 bg-cyan-500/10'
  const peerLabel =
    citation.is_peer_reviewed === true
      ? 'Peer-reviewed'
      : citation.is_peer_reviewed === false
        ? 'Preprint / Non-journal'
        : 'Review status unverified'

  return (
    <div
      className="rounded-md border p-2.5 text-xs space-y-1.5"
      style={{ borderColor: 'var(--ws-border-subtle)', background: 'var(--ws-card)' }}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          {safeUrl ? (
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-medium ws-title hover:underline"
              style={{ color: 'var(--ws-accent)' }}
            >
              <span className="break-words">{citation.source_title}</span>
              <ExternalLink size={11} className="shrink-0" />
            </a>
          ) : (
            <span className="font-medium ws-title">{citation.source_title}</span>
          )}
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] ws-subtle-text">
            {Array.isArray(citation.authors) && citation.authors.length > 0 && (
              <span>{citation.authors.slice(0, 3).join(', ')}{citation.authors.length > 3 ? ' et al.' : ''}</span>
            )}
            {citation.publication_year && <span>{citation.publication_year}</span>}
            {citation.publisher_or_repo && <span>· {citation.publisher_or_repo}</span>}
            {citation.doi && <span className="font-mono">DOI:{citation.doi}</span>}
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1">
          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium capitalize ${stanceColor}`}>
            {citation.stance || 'neutral'}
          </span>
          <span className="rounded border px-1.5 py-0.5 text-[10px] ws-muted" style={{ borderColor: 'var(--ws-border)' }}>
            {peerLabel}
          </span>
        </div>
      </div>
      {citation.extracted_passage && (
        <p className="text-[11px] leading-relaxed ws-muted">{citation.extracted_passage}</p>
      )}
    </div>
  )
}

export default function ResearchCopilotPanel({
  workspaceId,
  artifactType,
  candidate,
  readOnly = false,
  onClose,
  onWorkspaceUpdated,
  onRefreshWorkspace,
  onNotice,
}) {
  const artifactId = candidate?.id
  const artifactVersion = Number(candidate?.version || 1)
  const approvalStatus =
    artifactType === 'methodology'
      ? candidate?.status || 'proposed'
      : candidate?.status || 'proposed'

  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [input, setInput] = useState('')
  const [searchMode, setSearchMode] = useState('auto') // 'auto' | 'force' | 'off'
  const [streaming, setStreaming] = useState(false)
  const [streamStatus, setStreamStatus] = useState('')
  const [streamText, setStreamText] = useState('')
  const [liveCitations, setLiveCitations] = useState([])
  const [busyRevisionId, setBusyRevisionId] = useState('')
  const [proposingRevision, setProposingRevision] = useState(false)
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [interruptedText, setInterruptedText] = useState('')

  const abortRef = useRef(null)
  const sendingRef = useRef(false)
  const threadEndRef = useRef(null)

  const loadSession = useCallback(async () => {
    if (!workspaceId || !artifactType || !artifactId) return
    setLoading(true)
    setError('')
    try {
      const data = await getCandidateCopilotSession(workspaceId, artifactType, artifactId)
      setSession(data)
    } catch (err) {
      setError(err.message || 'Could not load Research Co-pilot session.')
    } finally {
      setLoading(false)
    }
  }, [workspaceId, artifactType, artifactId])

  useEffect(() => {
    if (!workspaceId || !artifactType || !artifactId) return undefined
    let cancelled = false
    Promise.resolve()
      .then(() => {
        if (!cancelled) {
          setLoading(true)
          setError('')
        }
        return getCandidateCopilotSession(workspaceId, artifactType, artifactId)
      })
      .then((data) => {
        if (!cancelled) setSession(data)
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || 'Could not load Research Co-pilot session.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
      abortRef.current?.abort()
    }
  }, [workspaceId, artifactType, artifactId])

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [session?.messages?.length, streamText, session?.revision_proposals?.length])

  const messages = useMemo(() => session?.messages || [], [session])
  const evidenceRefs = useMemo(() => session?.evidence_references || [], [session])
  const proposals = useMemo(() => session?.revision_proposals || [], [session])
  const quickActions = useMemo(() => session?.quick_actions || [], [session])

  const evidenceCounts = useMemo(() => {
    let supporting = 0
    let contradicting = 0
    for (const ev of evidenceRefs) {
      if (ev.stance === 'supporting') supporting += 1
      else if (ev.stance === 'contradicting') contradicting += 1
    }
    return { supporting, contradicting, total: evidenceRefs.length }
  }, [evidenceRefs])

  const proposalById = useMemo(() => {
    const map = {}
    for (const p of proposals) map[p.id] = p
    return map
  }, [proposals])

  const handleSend = async ({ text = input, actionKey = null, forceRevision = false } = {}) => {
    const cleanText = String(text || '').trim()
    if (!cleanText && !actionKey) return
    if (sendingRef.current || streaming || proposingRevision) return
    sendingRef.current = true

    setError('')
    setInterruptedText('')
    setStreaming(true)
    setStreamStatus('Connecting to Research Co-pilot...')
    setStreamText('')
    setLiveCitations([])

    if (!actionKey && text === input) {
      setInput('')
    }

    const controller = new AbortController()
    abortRef.current = controller

    const enableWebSearch =
      searchMode === 'force' ? true : searchMode === 'off' ? false : null

    const body = {
      message: cleanText,
      action_key: actionKey,
      enable_web_search: enableWebSearch,
      generate_revision: forceRevision || null,
    }

    let buffered = ''
    let started = false
    let completed = false
    let errored = false
    const collectedCitations = []
    try {
      await streamCandidateCopilotChat(workspaceId, artifactType, artifactId, body, {
        signal: controller.signal,
        onEvent: (eventName, data) => {
          if (eventName === 'message_start') {
            started = true
            if (data?.user_message) {
              setSession((prev) =>
                prev
                  ? {
                      ...prev,
                      messages: [...(prev.messages || []), data.user_message],
                    }
                  : prev,
              )
            }
            setStreamStatus('Analyzing candidate context...')
          } else if (eventName === 'agent_status') {
            if (data?.status) setStreamStatus(data.status)
          } else if (eventName === 'search_started') {
            setStreamStatus('Searching academic literature & external web sources...')
          } else if (eventName === 'citation') {
            if (data) {
              collectedCitations.push(data)
              setLiveCitations((prev) => [...prev, data])
            }
          } else if (eventName === 'message_delta') {
            const delta = data?.content || ''
            if (delta) {
              buffered += delta
              setStreamText(buffered)
            }
          } else if (eventName === 'revision_proposed') {
            if (data?.id) {
              setSession((prev) =>
                prev
                  ? {
                      ...prev,
                      revision_proposals: [
                        data,
                        ...(prev.revision_proposals || []).filter((p) => p.id !== data.id),
                      ],
                    }
                  : prev,
              )
            }
          } else if (eventName === 'message_complete') {
            completed = true
            setSession((prev) => {
              if (!prev) return prev
              const nextMessages = data?.assistant_message
                ? [...(prev.messages || []), data.assistant_message]
                : prev.messages || []
              const addedEvidence = Array.isArray(data?.cited_evidence) ? data.cited_evidence : []
              const mergedEvidence = [...addedEvidence, ...(prev.evidence_references || [])]
              const seenIds = new Set()
              const dedupEvidence = mergedEvidence.filter((e) => {
                if (!e?.id) return true
                if (seenIds.has(e.id)) return false
                seenIds.add(e.id)
                return true
              })
              const nextProposals = data?.proposed_revision
                ? [
                    data.proposed_revision,
                    ...(prev.revision_proposals || []).filter((p) => p.id !== data.proposed_revision.id),
                  ]
                : prev.revision_proposals || []
              return {
                ...prev,
                messages: nextMessages,
                evidence_references: dedupEvidence,
                revision_proposals: nextProposals,
              }
            })
          } else if (eventName === 'error') {
            errored = true
            if (collectedCitations.length > 0) {
              setSession((prev) => {
                if (!prev) return prev
                const merged = [...collectedCitations, ...(prev.evidence_references || [])]
                const seen = new Set()
                return {
                  ...prev,
                  evidence_references: merged.filter((e) => {
                    if (!e?.id) return true
                    if (seen.has(e.id)) return false
                    seen.add(e.id)
                    return true
                  }),
                }
              })
            }
            setError(data?.message || 'Research Co-pilot encountered a provider error.')
          }
        },
      })
      if (!completed && !errored && !controller.signal.aborted) {
        if (buffered.trim()) setInterruptedText(buffered)
        setError('SSE stream interrupted before completion. Your message was preserved.')
      }
    } catch (err) {
      if (!started && !actionKey && cleanText) {
        setInput(cleanText)
      }
      if (buffered.trim()) setInterruptedText(buffered)
      if (err.name === 'AbortError') {
        setError('Streaming stopped by researcher.')
      } else {
        setError(err.message || 'Streaming request failed.')
      }
    } finally {
      sendingRef.current = false
      abortRef.current = null
      setStreaming(false)
      setStreamStatus('')
      setStreamText('')
      setLiveCitations([])
    }
  }

  const handleExplicitRevision = async () => {
    if (sendingRef.current || proposingRevision || streaming) return
    sendingRef.current = true
    setError('')
    setInterruptedText('')
    setProposingRevision(true)
    try {
      const instruction =
        input.trim() ||
        'Address the issues and weaknesses identified in our Co-pilot discussion and produce an improved revision proposal.'
      const res = await createCandidateRevisionProposal(workspaceId, artifactType, artifactId, {
        instruction,
        include_web_search: searchMode === 'force',
      })
      if (input.trim()) setInput('')
      setSession((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          revision_proposals: res.proposal
            ? [res.proposal, ...(prev.revision_proposals || [])]
            : prev.revision_proposals || [],
          messages: res.message ? [...(prev.messages || []), res.message] : prev.messages || [],
        }
      })
    } catch (err) {
      setError(err.message || 'Could not generate revision proposal.')
    } finally {
      sendingRef.current = false
      setProposingRevision(false)
    }
  }

  const handleAcceptRevision = async (proposalId, body) => {
    setError('')
    setBusyRevisionId(proposalId)
    try {
      const res = await acceptCandidateRevision(workspaceId, proposalId, body)
      if (res.workspace) {
        onWorkspaceUpdated?.(res.workspace)
      } else {
        await onRefreshWorkspace?.()
      }
      await loadSession()
      onNotice?.(
        `Saved new candidate version v${res.artifact?.version || res.proposal?.accepted_version}. Explicit researcher approval is required before advancing.`,
      )
    } catch (err) {
      setError(err.message || 'Could not apply revision proposal.')
      if (err?.status === 409) {
        await onRefreshWorkspace?.().catch(() => {})
        await loadSession().catch(() => {})
      }
    } finally {
      setBusyRevisionId('')
    }
  }

  const handleRejectRevision = async (proposalId, body) => {
    setError('')
    setBusyRevisionId(proposalId)
    try {
      await rejectCandidateRevision(workspaceId, proposalId, body)
      await loadSession()
      onNotice?.('Revision proposal rejected; active candidate version unchanged.')
    } catch (err) {
      setError(err.message || 'Could not reject revision proposal.')
    } finally {
      setBusyRevisionId('')
    }
  }

  const handleReset = async () => {
    if (streaming || proposingRevision) return
    setError('')
    try {
      const fresh = await resetCandidateCopilotSession(workspaceId, artifactType, artifactId)
      setSession(fresh)
    } catch (err) {
      setError(err.message || 'Could not reset Co-pilot thread.')
    }
  }

  if (!candidate) return null

  return (
    <aside
      data-testid="research-copilot-panel"
      className="ws-card flex h-full min-h-[560px] max-h-[84vh] flex-col overflow-hidden"
      style={{ borderColor: 'rgba(147, 51, 234, 0.35)' }}
    >
      {/* Panel Header */}
      <div className="flex items-start justify-between gap-2 border-b px-4 py-3" style={{ borderColor: 'var(--ws-divider)', background: 'var(--ws-panel)' }}>
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold" style={{ color: 'var(--ws-accent)' }}>
              <Sparkles size={13} /> AI Research Co-pilot
            </span>
            <span className="rounded border px-1.5 py-0.5 text-[10px] font-medium ws-muted" style={{ borderColor: 'var(--ws-border)', background: 'var(--ws-card)' }}>
              {STAGE_LABEL[artifactType] || artifactType}
            </span>
            <span className="rounded border px-1.5 py-0.5 font-mono text-[10px] text-cyan-700 dark:text-cyan-300" style={{ borderColor: 'rgba(6, 182, 212, 0.35)', background: 'rgba(6, 182, 212, 0.08)' }}>
              v{artifactVersion}
            </span>
            <StatusBadge status={approvalStatus} />
          </div>
          <h3 className="truncate text-sm font-semibold ws-title" title={candidate.title}>
            {candidate.title || 'Untitled Candidate'}
          </h3>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={handleReset}
            disabled={streaming || proposingRevision}
            title="Start a fresh Co-pilot thread for this candidate"
            className="ws-btn-ghost !min-h-7 !px-2 text-[11px]"
          >
            <RotateCcw size={12} /> Reset
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Research Co-pilot"
              className="ws-btn-ghost !min-h-7 !px-1.5"
            >
              <X size={14} />
            </button>
          )}
        </div>
      </div>

      {/* Collapsible Retrieved Evidence Locker */}
      {evidenceCounts.total > 0 && (
        <div className="border-b px-4 py-2" style={{ borderColor: 'var(--ws-divider)', background: 'var(--ws-card-inset)' }}>
          <button
            type="button"
            onClick={() => setEvidenceOpen((v) => !v)}
            className="flex w-full items-center justify-between text-xs ws-muted hover:opacity-85"
          >
            <span className="inline-flex items-center gap-2">
              <BookOpen size={12} className="text-cyan-600 dark:text-cyan-400" />
              <span>Evidence Locker ({evidenceCounts.total})</span>
              {evidenceCounts.supporting > 0 && (
                <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300">
                  {evidenceCounts.supporting} supporting
                </span>
              )}
              {evidenceCounts.contradicting > 0 && (
                <span className="rounded bg-red-500/15 px-1.5 py-0.5 text-[10px] text-red-700 dark:text-red-300">
                  {evidenceCounts.contradicting} contradicting
                </span>
              )}
            </span>
            {evidenceOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
          </button>
          {evidenceOpen && (
            <div className="mt-2 max-h-56 space-y-2 overflow-y-auto pr-1 ws-scrollbar">
              {evidenceRefs.map((cit, idx) => (
                <CitationCard key={cit.id || idx} citation={cit} />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Conversation + Revision Feed */}
      <div className="flex-1 space-y-3 overflow-y-auto p-4 ws-scrollbar">
        {loading ? (
          <div className="flex items-center justify-center py-12 text-xs ws-muted">
            <LoaderCircle size={15} className="mr-2 animate-spin text-purple-400" />
            Loading Co-pilot conversation &amp; provenance...
          </div>
        ) : (
          <>
            {messages.length === 0 && proposals.length === 0 && !streaming && (
              <div className="ws-card-inset space-y-2 p-4 text-xs">
                <div className="flex items-center gap-2 font-medium ws-title">
                  <Bot size={14} className="text-purple-400" />
                  Ready to challenge &amp; refine this {STAGE_LABEL[artifactType]?.split('·')[1]?.trim() || 'candidate'}
                </div>
                <p className="leading-relaxed ws-muted">
                  Ask critical questions, inspect assumptions or methodological risks, search peer-reviewed literature &amp; external sources for supporting or contradictory findings, or request a structured versioned revision.
                </p>
              </div>
            )}

            {messages.map((msg) => {
              const isUser = msg.role === 'user'
              const linkedProp = msg.revision_proposal_id ? proposalById[msg.revision_proposal_id] : null
              const msgCitations = Array.isArray(msg.citations) ? msg.citations : []

              return (
                <div key={msg.id} className={`space-y-2 ${isUser ? 'pl-6' : ''}`}>
                  <div
                    className="rounded-lg border p-3 text-xs"
                    style={{
                      borderColor: isUser ? 'var(--ws-accent-border)' : 'var(--ws-border-subtle)',
                      background: isUser ? 'var(--ws-accent-soft)' : 'var(--ws-card-inset)',
                    }}
                  >
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] ws-subtle-text">
                      <span className="inline-flex items-center gap-1.5 font-medium ws-muted">
                        {isUser ? <User size={11} /> : <Bot size={11} style={{ color: 'var(--ws-accent)' }} />}
                        {isUser ? 'Researcher' : 'Ideoscribe Co-pilot'}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {msg.intent && !isUser && (
                          <span className="rounded border px-1.5 py-0.5 text-[10px]" style={{ borderColor: 'var(--ws-border)' }}>
                            {msg.intent.replaceAll('_', ' ')}
                          </span>
                        )}
                        {msg.telemetry?.latency_ms != null && !isUser && (
                          <span className="font-mono text-[10px]">{msg.telemetry.latency_ms}ms</span>
                        )}
                      </div>
                    </div>

                    {isUser ? (
                      <p className="whitespace-pre-wrap leading-relaxed ws-title">{msg.content}</p>
                    ) : (
                      <div className="leading-relaxed ws-title">
                        <WorkspaceMessageContent content={msg.content} />
                      </div>
                    )}

                    {msgCitations.length > 0 && !isUser && (
                      <div className="mt-2.5 space-y-1.5 border-t pt-2" style={{ borderColor: 'var(--ws-divider)' }}>
                        <div className="text-[10px] font-medium uppercase tracking-wider ws-subtle-text">
                          Retrieved Sources ({msgCitations.length})
                        </div>
                        <div className="space-y-1.5">
                          {msgCitations.slice(0, 5).map((cit, i) => (
                            <CitationCard key={cit.id || i} citation={cit} />
                          ))}
                        </div>
                      </div>
                    )}
                  </div>

                  {linkedProp && (
                    <RevisionReviewPanel
                      key={`${linkedProp.id}:${linkedProp.status}`}
                      proposal={linkedProp}
                      readOnly={readOnly}
                      busy={busyRevisionId === linkedProp.id}
                      onAccept={handleAcceptRevision}
                      onReject={handleRejectRevision}
                    />
                  )}
                </div>
              )
            })}

            {/* Standalone proposals not tied to a chat message */}
            {proposals
              .filter((p) => !messages.some((m) => m.revision_proposal_id === p.id))
              .map((p) => (
                <RevisionReviewPanel
                  key={p.id}
                  proposal={p}
                  readOnly={readOnly}
                  busy={busyRevisionId === p.id}
                  onAccept={handleAcceptRevision}
                  onReject={handleRejectRevision}
                />
              ))}

            {streaming && (
              <div
                className="rounded-lg border p-3 text-xs space-y-2"
                style={{ borderColor: 'rgba(6, 182, 212, 0.35)', background: 'var(--ws-card-inset)' }}
              >
                <div className="flex items-center justify-between text-[11px] text-cyan-700 dark:text-cyan-300">
                  <span className="inline-flex items-center gap-1.5">
                    <LoaderCircle size={12} className="animate-spin" />
                    {streamStatus || 'Working...'}
                  </span>
                  <button
                    type="button"
                    onClick={() => abortRef.current?.abort()}
                    className="ws-btn-ghost !min-h-6 !px-2 text-[10px] text-red-500"
                  >
                    <Square size={10} /> Stop
                  </button>
                </div>
                {liveCitations.length > 0 && (
                  <div className="space-y-1">
                    {liveCitations.slice(0, 3).map((cit, i) => (
                      <CitationCard key={cit.id || i} citation={cit} />
                    ))}
                  </div>
                )}
                {streamText && (
                  <div className="leading-relaxed ws-title">
                    <WorkspaceMessageContent content={streamText} />
                  </div>
                )}
              </div>
            )}

            {!streaming && interruptedText && (
              <div
                className="rounded-lg border p-3 text-xs space-y-1.5"
                style={{ borderColor: 'rgba(214, 168, 79, 0.45)', background: 'rgba(214, 168, 79, 0.08)' }}
              >
                <div className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
                  Partial streamed output before interruption (not finalized)
                </div>
                <div className="leading-relaxed ws-title">
                  <WorkspaceMessageContent content={interruptedText} />
                </div>
              </div>
            )}
          </>
        )}
        <div ref={threadEndRef} />
      </div>

      {/* Error Notice */}
      {error && (
        <div className="mx-4 mb-2 flex items-start gap-2 rounded-md border px-3 py-2 text-xs text-red-700 dark:text-red-300" style={{ borderColor: 'rgba(239, 68, 68, 0.35)', background: 'rgba(239, 68, 68, 0.08)' }}>
          <AlertCircle size={13} className="mt-0.5 shrink-0" />
          <span className="flex-1">{error}</span>
          <button type="button" onClick={() => setError('')} className="opacity-70 hover:opacity-100"><X size={12} /></button>
        </div>
      )}

      {/* Quick Actions & Composer */}
      {!readOnly && (
        <div className="space-y-2.5 border-t p-3" style={{ borderColor: 'var(--ws-divider)', background: 'var(--ws-panel)' }}>
          {quickActions.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {quickActions.map((qa) => (
                <button
                  key={qa.key}
                  type="button"
                  disabled={streaming || proposingRevision}
                  onClick={() => handleSend({ text: qa.prompt, actionKey: qa.key })}
                  className="rounded-md border px-2 py-1 text-[11px] transition ws-title hover:border-purple-500/60 disabled:opacity-40"
                  style={{ borderColor: 'var(--ws-border)', background: 'var(--ws-card)' }}
                >
                  {qa.label}
                </button>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <div className="inline-flex items-center gap-1 rounded-md border p-0.5" style={{ borderColor: 'var(--ws-border)', background: 'var(--ws-input)' }}>
              <Globe size={11} className="ml-1.5 text-cyan-600 dark:text-cyan-400" />
              {[
                { key: 'auto', label: 'Auto Research' },
                { key: 'force', label: 'Web + Literature' },
                { key: 'off', label: 'Direct Only' },
              ].map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setSearchMode(opt.key)}
                  className={`rounded px-2 py-0.5 text-[11px] transition ${
                    searchMode === opt.key
                      ? 'font-medium ws-title'
                      : 'ws-muted hover:opacity-85'
                  }`}
                  style={
                    searchMode === opt.key
                      ? { background: 'var(--ws-accent-soft)', color: 'var(--ws-accent)' }
                      : undefined
                  }
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <button
              type="button"
              disabled={streaming || proposingRevision}
              onClick={handleExplicitRevision}
              className="ws-btn-secondary !min-h-7 !px-2.5 text-[11px]"
              title="Generate a structured field-level revision proposal from the discussion and evidence"
            >
              {proposingRevision ? (
                <LoaderCircle size={12} className="animate-spin text-purple-400" />
              ) : (
                <GitCompare size={12} className="text-purple-400" />
              )}
              Propose Revision
            </button>
          </div>

          <div className="flex items-end gap-2">
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  handleSend()
                }
              }}
              disabled={streaming || proposingRevision}
              placeholder="Challenge assumptions, ask for contradicting studies, or request improvements..."
              className="ws-textarea flex-1 text-xs"
            />
            <button
              type="button"
              disabled={!input.trim() || streaming || proposingRevision}
              onClick={() => handleSend()}
              aria-label="Send message to Research Co-pilot"
              className="ws-btn-primary !min-h-9 !px-3"
            >
              {streaming ? <LoaderCircle size={14} className="animate-spin" /> : <Send size={14} />}
            </button>
          </div>
        </div>
      )}
    </aside>
  )
}
