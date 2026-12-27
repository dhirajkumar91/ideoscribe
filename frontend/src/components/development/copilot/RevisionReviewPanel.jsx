import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  GitCompare,
  LoaderCircle,
  Pencil,
  X,
} from 'lucide-react'
import { StatusBadge } from '../ui/DevPrimitives'
import { safeExternalUrl } from '../../../utils/projectConversation'

function formatDiffValue(val) {
  if (val === null || val === undefined || val === '') return '— (empty)'
  if (Array.isArray(val)) {
    if (val.length === 0) return '— (empty list)'
    return val
      .map((item) => (typeof item === 'string' ? `• ${item}` : `• ${JSON.stringify(item)}`))
      .join('\n')
  }
  if (typeof val === 'object') {
    return JSON.stringify(val, null, 2)
  }
  return String(val)
}

function toEditableValue(val) {
  if (Array.isArray(val)) {
    return val.every((item) => typeof item === 'string')
      ? val.join('\n')
      : JSON.stringify(val, null, 2)
  }
  if (val && typeof val === 'object') {
    return JSON.stringify(val, null, 2)
  }
  return val == null ? '' : String(val)
}

function parseEditedValue(rawText, originalSample) {
  if (Array.isArray(originalSample)) {
    if (originalSample.length === 0 || originalSample.every((item) => typeof item === 'string')) {
      return String(rawText || '')
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
    }
    try {
      const parsed = JSON.parse(rawText)
      return Array.isArray(parsed) ? parsed : originalSample
    } catch {
      return originalSample
    }
  }
  if (originalSample && typeof originalSample === 'object') {
    try {
      return JSON.parse(rawText)
    } catch {
      return originalSample
    }
  }
  return String(rawText || '').trim()
}

export default function RevisionReviewPanel({
  proposal,
  readOnly = false,
  busy = false,
  onAccept,
  onReject,
}) {
  const [editing, setEditing] = useState(false)
  const [reviewerNotes, setReviewerNotes] = useState('')
  const [editDraft, setEditDraft] = useState(() => {
    const out = {}
    const content = proposal?.proposed_content || {}
    for (const [k, v] of Object.entries(content)) {
      out[k] = toEditableValue(v)
    }
    return out
  })

  const diffItems = useMemo(() => proposal?.diff_items || [], [proposal])
  const isOpen = proposal?.status === 'proposed'
  const evidenceRefs = useMemo(() => proposal?.evidence_references || [], [proposal])

  if (!proposal) return null

  const statusTone =
    proposal.status === 'accepted'
      ? 'approved'
      : proposal.status === 'rejected'
        ? 'rejected'
        : proposal.status === 'superseded'
          ? 'draft'
          : 'in_progress'

  const editableItems = diffItems.length
    ? diffItems.map((d) => ({ field: d.field, label: d.label }))
    : Object.keys(proposal.proposed_content || {}).map((k) => ({ field: k, label: k }))

  const handleAccept = () => {
    if (!editing) {
      onAccept?.(proposal.id, { reviewer_notes: reviewerNotes.trim() })
      return
    }
    const editedPayload = {}
    const baseline = proposal.proposed_content || {}
    for (const { field } of editableItems) {
      if (field === 'model_strategy' && proposal.parent_snapshot?.model_strategy === 'custom_from_scratch') {
        editedPayload[field] = 'custom_from_scratch'
        continue
      }
      if (Object.prototype.hasOwnProperty.call(editDraft, field)) {
        editedPayload[field] = parseEditedValue(editDraft[field], baseline[field])
      }
    }
    onAccept?.(proposal.id, {
      edited_content: editedPayload,
      reviewer_notes: reviewerNotes.trim(),
    })
  }

  return (
    <div
      data-testid="copilot-revision-proposal"
      className="ws-card-inset space-y-3 border p-3.5"
      style={{
        borderColor: isOpen ? 'var(--ws-accent-border)' : 'var(--ws-border)',
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <GitCompare size={14} className="text-purple-400" />
          <span className="text-xs font-semibold ws-title">
            Revision Proposal: v{proposal.parent_version} → v
            {proposal.accepted_version || proposal.parent_version + 1}
          </span>
          <StatusBadge status={statusTone} label={proposal.status} />
        </div>
        {proposal.ai_model && (
          <span className="font-mono text-[10px] ws-subtle-text">{proposal.ai_model}</span>
        )}
      </div>

      {proposal.explanation && (
        <p className="whitespace-pre-line text-xs leading-relaxed ws-muted">
          {proposal.explanation}
        </p>
      )}

      {diffItems.length > 0 ? (
        <div className="space-y-2">
          {diffItems.map((diff) => (
            <div
              key={diff.field}
              className="rounded-md border p-2.5 text-xs"
              style={{ borderColor: 'var(--ws-border-subtle)', background: 'var(--ws-card)' }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium ws-title">{diff.label || diff.field}</span>
                <span
                  className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider"
                  style={{
                    background:
                      diff.change_type === 'added'
                        ? 'rgba(16, 185, 129, 0.14)'
                        : diff.change_type === 'removed'
                          ? 'rgba(239, 68, 68, 0.14)'
                          : 'rgba(6, 182, 212, 0.14)',
                    color:
                      diff.change_type === 'added'
                        ? '#10B981'
                        : diff.change_type === 'removed'
                          ? '#EF4444'
                          : '#06B6D4',
                  }}
                >
                  {diff.change_type}
                </span>
              </div>
              {diff.reason && <p className="mt-1 text-[11px] ws-subtle-text">Reason: {diff.reason}</p>}
              <div className="mt-2 grid gap-2 @xl:grid-cols-2">
                <div className="rounded border p-2" style={{ borderColor: 'rgba(239, 68, 68, 0.25)', background: 'rgba(239, 68, 68, 0.05)' }}>
                  <div className="text-[10px] font-medium uppercase tracking-wider text-red-400">
                    Before (v{proposal.parent_version})
                  </div>
                  <pre className="mt-1 whitespace-pre-wrap break-words font-sans text-[11px] leading-relaxed ws-muted">
                    {formatDiffValue(diff.before)}
                  </pre>
                </div>
                <div className="rounded border p-2" style={{ borderColor: 'rgba(16, 185, 129, 0.28)', background: 'rgba(16, 185, 129, 0.06)' }}>
                  <div className="text-[10px] font-medium uppercase tracking-wider text-emerald-400">
                    Proposed (v{proposal.accepted_version || proposal.parent_version + 1})
                  </div>
                  <pre className="mt-1 whitespace-pre-wrap break-words font-sans text-[11px] leading-relaxed ws-title">
                    {formatDiffValue(diff.after)}
                  </pre>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-md border p-2.5 text-xs ws-muted" style={{ borderColor: 'var(--ws-border-subtle)' }}>
          No field changes detected compared to v{proposal.parent_version}. You can use &ldquo;Edit Before Accepting&rdquo; to tailor specific fields.
        </div>
      )}

      {evidenceRefs.length > 0 && (
        <div className="space-y-1">
          <div className="text-[11px] font-medium ws-muted">Grounded Evidence Used ({evidenceRefs.length})</div>
          <div className="flex flex-wrap gap-1.5">
            {evidenceRefs.slice(0, 6).map((ev, idx) => {
              const safeUrl = safeExternalUrl(ev.url)
              const label = `${ev.source_title}${ev.publication_year ? ` (${ev.publication_year})` : ''}`
              return safeUrl ? (
                <a
                  key={idx}
                  href={safeUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] ws-title hover:underline"
                  style={{ borderColor: 'var(--ws-border)', background: 'var(--ws-card)' }}
                >
                  <span
                    className={
                      ev.stance === 'contradicting'
                        ? 'text-red-400'
                        : ev.stance === 'supporting'
                          ? 'text-emerald-400'
                          : 'text-cyan-400'
                    }
                  >
                    ●
                  </span>
                  <span className="max-w-[200px] truncate">{label}</span>
                  <ExternalLink size={10} />
                </a>
              ) : (
                <span key={idx} className="rounded border px-2 py-0.5 text-[11px] ws-subtle-text" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                  {label}
                </span>
              )
            })}
          </div>
        </div>
      )}

      {editing && isOpen && !readOnly && (
        <div className="space-y-2.5 rounded-md border p-3" style={{ borderColor: 'var(--ws-border-active)', background: 'var(--ws-panel)' }}>
          <div className="text-[11px] font-semibold ws-title">Edit Proposed Fields Before Accepting</div>
          {proposal.artifact_type === 'solution_design' &&
            proposal.parent_snapshot?.model_strategy === 'custom_from_scratch' &&
            !editableItems.some((item) => item.field === 'model_strategy') && (
              <label className="block space-y-1">
                <span className="text-[11px] font-medium ws-muted">
                  Model Strategy (locked: custom_from_scratch)
                </span>
                <textarea
                  rows={1}
                  disabled
                  readOnly
                  value="custom_from_scratch"
                  className="ws-textarea text-xs opacity-75"
                />
              </label>
          )}
          {editableItems.map(({ field, label }) => {
            const lockedStrategy =
              field === 'model_strategy' && proposal.parent_snapshot?.model_strategy === 'custom_from_scratch'
            return (
              <label key={field} className="block space-y-1">
                <span className="text-[11px] font-medium ws-muted">
                  {label} {lockedStrategy ? '(locked: custom_from_scratch)' : ''}
                </span>
                <textarea
                  rows={3}
                  disabled={lockedStrategy || busy}
                  value={editDraft[field] ?? ''}
                  onChange={(e) => setEditDraft((prev) => ({ ...prev, [field]: e.target.value }))}
                  className="ws-textarea text-xs"
                />
              </label>
            )
          })}
        </div>
      )}

      {isOpen && !readOnly && (
        <div className="space-y-2.5 border-t pt-2.5" style={{ borderColor: 'var(--ws-divider)' }}>
          <div className="flex items-start gap-2 rounded-md border px-2.5 py-2 text-[11px] text-amber-800 dark:text-amber-300" style={{ borderColor: 'rgba(214, 168, 79, 0.35)', background: 'rgba(214, 168, 79, 0.08)' }}>
            <AlertTriangle size={13} className="mt-0.5 shrink-0" />
            <span>
              Accepting saves v{proposal.parent_version + 1} and preserves v{proposal.parent_version} in history. Prior approval is cleared until you explicitly approve the new version.
            </span>
          </div>
          <input
            value={reviewerNotes}
            onChange={(e) => setReviewerNotes(e.target.value)}
            disabled={busy}
            placeholder="Optional reviewer notes for version history..."
            className="ws-input !min-h-8 text-xs"
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleAccept}
              className="ws-btn-primary !bg-emerald-600 hover:!bg-emerald-500 text-xs"
            >
              {busy ? <LoaderCircle size={12} className="animate-spin" /> : <CheckCircle2 size={13} />}
              {editing ? `Save Edited v${proposal.parent_version + 1}` : `Accept & Create v${proposal.parent_version + 1}`}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setEditing((v) => !v)}
              className="ws-btn-secondary text-xs"
            >
              <Pencil size={12} /> {editing ? 'Cancel Editing' : 'Edit Before Accepting'}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => onReject?.(proposal.id, { reviewer_notes: reviewerNotes.trim() })}
              className="ws-btn-ghost text-xs text-red-400 hover:text-red-300"
            >
              <X size={12} /> Reject
            </button>
          </div>
        </div>
      )}

      {proposal.status === 'accepted' && (
        <div className="rounded border px-2.5 py-1.5 text-[11px] text-emerald-300" style={{ borderColor: 'rgba(16, 185, 129, 0.3)', background: 'rgba(16, 185, 129, 0.08)' }}>
          Accepted into v{proposal.accepted_version}. Review updated artifact and approve explicitly when ready.
        </div>
      )}
    </div>
  )
}
