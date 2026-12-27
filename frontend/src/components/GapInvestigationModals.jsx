import { useState } from 'react'
import { Check, GitFork, LoaderCircle, Plus, ShieldCheck, Sparkles, X } from 'lucide-react'

function ModalShell({ title, subtitle, onClose, children, maxWidth = 'max-w-2xl' }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[1px]">
      <div
        role="dialog"
        aria-modal="true"
        className={`ws-modal flex max-h-[90vh] w-full ${maxWidth} flex-col overflow-hidden shadow-2xl`}
      >
        <div className="flex shrink-0 items-center justify-between border-b ws-border-subtle px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="truncate text-sm font-semibold ws-title">{title}</h2>
            {subtitle && <p className="mt-0.5 truncate text-xs ws-muted">{subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close modal" className="ws-btn-ghost p-1.5">
            <X size={16} />
          </button>
        </div>
        <div className="ws-scrollbar min-h-0 flex-1 overflow-y-auto p-5 text-xs">{children}</div>
      </div>
    </div>
  )
}

export function GapVerifyModal({ gap, busy, onRun, onClose }) {
  const [mode, setMode] = useState('combined')
  const [queries, setQueries] = useState('')
  const [focusContradictions, setFocusContradictions] = useState(true)

  if (!gap) return null

  return (
    <ModalShell
      title="Check if this gap is still open"
      subtitle={gap.title}
      onClose={onClose}
      maxWidth="max-w-lg"
    >
      <div className="space-y-4">
        <div className="space-y-2">
          <p className="ws-label">How should we check it?</p>
          {[
            ['combined', 'AI review + web search (recommended)', 'Most thorough: the AI reviews the gap and searches published work for anyone who already solved it.'],
            ['llm', 'AI review only', 'Fast: the AI checks assumptions and scope against your papers. It does not search for newer work.'],
            ['web', 'Web search only', 'Searches published work for competing papers, datasets and contradicting evidence.'],
          ].map(([value, heading, desc]) => (
            <label
              key={value}
              className="ws-card-inset flex cursor-pointer items-start gap-2.5 p-3"
              style={mode === value ? { borderColor: 'var(--ws-accent)' } : undefined}
            >
              <input
                type="radio"
                name="verification-mode"
                checked={mode === value}
                onChange={() => setMode(value)}
                className="mt-0.5 accent-[var(--ws-accent)]"
              />
              <div>
                <p className="font-medium ws-title">{heading}</p>
                <p className="mt-0.5 text-[11px] ws-muted">{desc}</p>
              </div>
            </label>
          ))}
        </div>

        <label className="block space-y-1">
          <span className="ws-label">Specific search terms (optional, one per line)</span>
          <textarea
            rows={3}
            value={queries}
            onChange={(e) => setQueries(e.target.value)}
            placeholder="Optional custom queries for verification..."
            className="ws-textarea text-xs"
          />
        </label>

        <label className="flex items-center gap-2 text-xs ws-title">
          <input
            type="checkbox"
            checked={focusContradictions}
            onChange={(e) => setFocusContradictions(e.target.checked)}
            className="ws-checkbox"
          />
          Specifically probe for contradicting studies or already-solved systems
        </label>

        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              onRun({
                mode,
                focus_contradictions: focusContradictions,
                search_queries: queries.split('\n').map((q) => q.trim()).filter(Boolean),
              })
            }
            className="ws-btn-primary px-4 py-1.5 text-xs"
          >
            {busy ? <LoaderCircle size={13} className="animate-spin" /> : <ShieldCheck size={13} />}
            Run Verification
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function GapEditModal({ gap, busy, onProposeLLM, onConfirmEdit, onClose }) {
  const [title, setTitle] = useState(gap?.title || '')
  const [description, setDescription] = useState(gap?.description || '')
  const [researchQuestion, setResearchQuestion] = useState(gap?.research_question || '')
  const [dimension, setDimension] = useState(gap?.primary_dimension || 'general')
  const [reason, setReason] = useState('Refined gap scope during investigation')
  const [instruction, setInstruction] = useState('')
  const [llmPreview, setLlmPreview] = useState(null)

  if (!gap) return null

  async function handleGenerateRefinement() {
    const proposal = await onProposeLLM({ instruction, rationale: reason })
    if (proposal?.proposal_payload?.after) {
      setLlmPreview(proposal)
      const after = proposal.proposal_payload.after
      setTitle(after.title || title)
      setDescription(after.description || description)
      setResearchQuestion(after.research_question || researchQuestion)
      setDimension(after.primary_dimension || dimension)
      setReason(proposal.rationale || reason)
    }
  }

  return (
    <ModalShell
      title="Edit this gap"
      subtitle="Your earlier wording is kept in the gap’s history."
      onClose={onClose}
    >
      <div className="space-y-4">
        <div className="ws-card-inset space-y-2 p-3">
          <p className="ws-label">Ask the AI to suggest a sharper wording</p>
          <div className="flex gap-2">
            <input
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder="e.g., Narrow to speaker-independent severe dysarthria evaluation"
              className="ws-input flex-1 text-xs"
            />
            <button
              type="button"
              disabled={busy}
              onClick={handleGenerateRefinement}
              className="ws-btn-secondary shrink-0 px-3 text-xs"
            >
              <Sparkles size={13} /> Suggest
            </button>
          </div>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          <div className="ws-card-inset space-y-2 p-3">
            <p className="ws-label">Before (v{gap.current_version_number || 1})</p>
            <p className="font-semibold ws-title">{gap.title}</p>
            <p className="leading-5 ws-muted">{gap.description}</p>
            {gap.research_question && (
              <p className="text-[11px] ws-subtle-text">RQ: {gap.research_question}</p>
            )}
          </div>

          <div className="space-y-2.5">
            <label className="block space-y-1">
              <span className="ws-label">After · Revised Title</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} className="ws-input text-xs" />
            </label>
            <label className="block space-y-1">
              <span className="ws-label">After · Description</span>
              <textarea rows={4} value={description} onChange={(e) => setDescription(e.target.value)} className="ws-textarea text-xs" />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">
                <span className="ws-label">Research Question</span>
                <input value={researchQuestion} onChange={(e) => setResearchQuestion(e.target.value)} className="ws-input text-xs" />
              </label>
              <label className="space-y-1">
                <span className="ws-label">Dimension</span>
                <input value={dimension} onChange={(e) => setDimension(e.target.value)} className="ws-input text-xs" />
              </label>
            </div>
            <label className="block space-y-1">
              <span className="ws-label">Why are you changing it?</span>
              <input value={reason} onChange={(e) => setReason(e.target.value)} className="ws-input text-xs" />
            </label>
          </div>
        </div>

        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy || !title.trim() || !description.trim()}
            onClick={() =>
              onConfirmEdit({
                proposal_id: llmPreview?.id || null,
                title: title.trim(),
                description: description.trim(),
                research_question: researchQuestion.trim(),
                primary_dimension: dimension.trim(),
                change_reason: reason.trim(),
              })
            }
            className="ws-btn-primary px-4 py-1.5 text-xs"
          >
            <Check size={13} /> Approve & Save v{(gap.current_version_number || 1) + 1}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function GapSplitModal({ gap, busy, onProposeSplit, onApproveSplit, onClose }) {
  const [children, setChildren] = useState([
    { title: '', description: '', primary_dimension: gap?.primary_dimension || 'general' },
    { title: '', description: '', primary_dimension: gap?.primary_dimension || 'general' },
  ])
  const [rationale, setRationale] = useState('Separate independent sub-problems for targeted investigation')
  const [proposalId, setProposalId] = useState(null)

  if (!gap) return null

  async function handleAISplit() {
    const prop = await onProposeSplit({ use_llm: true, rationale })
    if (prop?.proposal_payload?.children?.length) {
      setProposalId(prop.id)
      setChildren(prop.proposal_payload.children)
      setRationale(prop.rationale || rationale)
    }
  }

  return (
    <ModalShell title="Split into smaller gaps" subtitle={`From: ${gap.title}`} onClose={onClose}>
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <p className="ws-muted">Child gaps enter &ldquo;active&rdquo; state while preserving the parent gap.</p>
          <button type="button" disabled={busy} onClick={handleAISplit} className="ws-btn-secondary px-3 py-1 text-xs">
            <Sparkles size={13} /> Propose with AI
          </button>
        </div>

        <div className="space-y-3">
          {children.map((child, idx) => (
            <div key={idx} className="ws-card-inset space-y-2 p-3">
              <div className="flex items-center justify-between">
                <span className="ws-label">Child Gap #{idx + 1}</span>
                {children.length > 2 && (
                  <button
                    type="button"
                    onClick={() => setChildren((items) => items.filter((_, i) => i !== idx))}
                    className="ws-btn-ghost px-1.5 py-0.5 text-[11px]"
                  >
                    Remove
                  </button>
                )}
              </div>
              <input
                value={child.title}
                onChange={(e) => setChildren((items) => items.map((c, i) => i === idx ? { ...c, title: e.target.value } : c))}
                placeholder="Child gap title"
                className="ws-input text-xs"
              />
              <textarea
                rows={2}
                value={child.description}
                onChange={(e) => setChildren((items) => items.map((c, i) => i === idx ? { ...c, description: e.target.value } : c))}
                placeholder="Focused sub-problem description"
                className="ws-textarea text-xs"
              />
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => setChildren((items) => [...items, { title: '', description: '', primary_dimension: gap.primary_dimension || 'general' }])}
            className="ws-btn-ghost px-2.5 py-1 text-xs"
          >
            <Plus size={12} /> Add Child Gap
          </button>
          <input
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
            placeholder="Split rationale"
            className="ws-input w-72 text-xs"
          />
        </div>

        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy || children.some((c) => !c.title.trim() || !c.description.trim())}
            onClick={() => onApproveSplit({ proposal_id: proposalId, children, rationale })}
            className="ws-btn-primary px-4 py-1.5 text-xs"
          >
            <GitFork size={13} /> Create these gaps
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function RelatedGapModal({ gap, busy, onCreateRelated, onClose }) {
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [dimension, setDimension] = useState(gap?.primary_dimension || 'general')
  const [rationale, setRationale] = useState('Discovered during gap investigation')

  return (
    <ModalShell
      title="Add a related gap"
      subtitle={gap ? `Linked to: ${gap.title}` : 'Write down a gap you found yourself'}
      onClose={onClose}
      maxWidth="max-w-lg"
    >
      <div className="space-y-3">
        <label className="block space-y-1">
          <span className="ws-label">Title</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="New related gap title" className="ws-input text-xs" />
        </label>
        <label className="block space-y-1">
          <span className="ws-label">Description</span>
          <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Describe the newly surfaced research gap" className="ws-textarea text-xs" />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1">
            <span className="ws-label">Dimension</span>
            <input value={dimension} onChange={(e) => setDimension(e.target.value)} className="ws-input text-xs" />
          </label>
          <label className="space-y-1">
            <span className="ws-label">Why is this a gap?</span>
            <input value={rationale} onChange={(e) => setRationale(e.target.value)} className="ws-input text-xs" />
          </label>
        </div>
        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy || !title.trim() || !description.trim()}
            onClick={() => onCreateRelated({ title: title.trim(), description: description.trim(), primary_dimension: dimension.trim(), rationale: rationale.trim() })}
            className="ws-btn-primary px-4 py-1.5 text-xs"
          >
            Add gap
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function GapDecisionModal({ mode, gap, busy, onConfirm, onClose }) {
  const [reason, setReason] = useState('')
  const [notes, setNotes] = useState('')
  if (!gap || !mode) return null

  return (
    <ModalShell title="Discard this gap?" subtitle={gap.title} onClose={onClose} maxWidth="max-w-md">
      <div className="space-y-3">
        <p className="ws-muted">
          Discarding moves this gap out of active lists into Discarded while preserving its versions, evidence, and conversation history so you can restore it later.
        </p>
        <label className="block space-y-1">
          <span className="ws-label">Reason (optional)</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="State reason for discarding..." className="ws-input text-xs" />
        </label>
        <label className="block space-y-1">
          <span className="ws-label">Notes</span>
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} className="ws-textarea text-xs" />
        </label>
        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onConfirm({ reason: reason.trim(), notes: notes.trim() })}
            className="ws-btn-primary px-4 py-1.5 text-xs"
            style={{ backgroundColor: 'var(--ws-error)' }}
          >
            Confirm discard
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function GapFinalizeModal({
  gap,
  detail,
  busy,
  approvedResult = null,
  onFinalize,
  onProceedToDevelopment,
  onClose,
}) {
  const active = detail || gap
  const [finalNotes, setFinalNotes] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  if (!active) return null

  const supporting = detail?.supporting_evidence || active.evidence_summary || []
  const contradicting = detail?.contradicting_evidence || []
  const reports = detail?.verification_reports || []

  if (approvedResult) {
    const snap = approvedResult.finalized_snapshot || approvedResult
    return (
      <ModalShell
        title="Gap confirmed"
        subtitle="This version is locked, so everything you build next stays tied to it."
        onClose={onClose}
      >
        <div className="space-y-4">
          <div
            className="ws-card-inset space-y-2 border p-4"
            style={{ borderColor: 'rgba(34, 197, 94, 0.4)', backgroundColor: 'rgba(34, 197, 94, 0.08)' }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-sm font-semibold ws-title">
                <Check size={15} style={{ color: 'var(--ws-success)' }} />
                Gap confirmed and locked
              </span>
              <span
                className="rounded px-2 py-0.5 text-[10px] font-semibold"
                style={{ backgroundColor: 'rgba(34, 197, 94, 0.16)', color: 'var(--ws-success)' }}
              >
                Confirmed · v{approvedResult.current_version_number || active.current_version_number || 1}
              </span>
            </div>
            <p className="text-xs leading-5 ws-title">
              Next, plan your hypothesis, method and model for this gap. You can change the gap later by reopening it.
            </p>
            <p className="text-xs leading-5 ws-muted">
              Only confirmed gaps can move on to planning and building, so your work always points to a fixed version of the gap.
            </p>
          </div>

          <details className="text-xs">
          <summary className="cursor-pointer ws-subtle-text">Technical details</summary>
          <div className="mt-2 grid gap-3 sm:grid-cols-2">
            <div className="ws-card-inset p-3">
              <p className="ws-label">Locked version ID</p>
              <p className="mt-1 font-mono text-[11px] ws-title">
                {snap.id || approvedResult.finalized_snapshot_id || 'Locked'}
              </p>
            </div>
            <div className="ws-card-inset p-3">
              <p className="ws-label">Checksum</p>
              <p className="mt-1 font-mono text-[11px] ws-title">
                {snap.content_checksum ? snap.content_checksum.slice(0, 16) : 'SHA-256 verified'}
              </p>
            </div>
          </div>
          </details>

          <div className="flex flex-wrap justify-between gap-2 border-t ws-border-subtle pt-3">
            <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">
              Not now
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => onProceedToDevelopment?.(approvedResult)}
              className="ws-btn-primary px-4 py-2 text-xs"
            >
              {busy ? <LoaderCircle size={13} className="animate-spin" /> : <Check size={13} />}
              Start building on this gap
            </button>
          </div>
        </div>
      </ModalShell>
    )
  }

  return (
    <ModalShell
      title={active.status === 'verified' ? 'Finish confirming this gap' : 'Confirm this gap'}
      subtitle="Confirming locks this version of the gap, so you can plan and build on it."
      onClose={onClose}
    >
      <div className="space-y-4">
        <div className="ws-card-inset space-y-2 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold ws-title">{active.title}</h3>
            <span className="ws-badge-accent">v{active.current_version_number || 1} · {active.primary_dimension}</span>
          </div>
          <p className="leading-5 ws-muted">{active.description}</p>
          {active.research_question && (
            <p className="text-[11px] ws-title"><span className="font-semibold">Research question:</span> {active.research_question}</p>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div className="ws-card-inset p-3">
            <p className="ws-label">From your papers</p>
            <p className="mt-1 font-semibold ws-title">{(active.originating_papers || []).length}</p>
          </div>
          <div className="ws-card-inset p-3">
            <p className="ws-label">Supporting sources</p>
            <p className="mt-1 font-semibold" style={{ color: 'var(--ws-success)' }}>{supporting.length}</p>
          </div>
          <div className="ws-card-inset p-3">
            <p className="ws-label">Sources against it</p>
            <p className="mt-1 font-semibold" style={{ color: contradicting.length ? 'var(--ws-warning)' : 'var(--ws-text-primary)' }}>
              {contradicting.length} ({reports.length} check{reports.length === 1 ? '' : 's'} run)
            </p>
          </div>
        </div>

        <label className="block space-y-1">
          <span className="ws-label">Your notes (optional)</span>
          <textarea
            rows={2}
            value={finalNotes}
            onChange={(e) => setFinalNotes(e.target.value)}
            placeholder="Why this gap is worth pursuing, limits you accept, what to focus on next…"
            className="ws-textarea text-xs"
          />
        </label>

        <label className="ws-card-inset flex items-start gap-2.5 p-3">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
            className="ws-checkbox mt-0.5"
          />
          <span className="text-xs ws-title">
            I’ve reviewed this gap and want to lock this version so I can build on it.
          </span>
        </label>

        <div className="flex justify-end gap-2 border-t ws-border-subtle pt-3">
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button
            type="button"
            disabled={busy || !confirmed}
            onClick={() => onFinalize({ final_notes: finalNotes.trim(), confirmed: true })}
            className="ws-btn-primary px-4 py-1.5 text-xs"
          >
            {busy ? <LoaderCircle size={13} className="animate-spin" /> : <Check size={13} />}
            Confirm this gap
          </button>
        </div>
      </div>
    </ModalShell>
  )
}
