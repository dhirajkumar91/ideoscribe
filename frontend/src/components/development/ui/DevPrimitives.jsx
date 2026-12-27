import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  History,
  LoaderCircle,
  MoreHorizontal,
  ShieldCheck,
  X,
} from 'lucide-react'

const SEMANTIC_STATUS_MAP = {
  approved: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Approved' },
  completed: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Completed' },
  verified: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Verified' },
  succeeded: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Succeeded' },
  passed: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Passed' },
  valid: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Valid' },
  ready: { bg: 'rgb(16 185 129 / 14%)', color: '#34d399', border: 'rgb(16 185 129 / 36%)', label: 'Ready' },

  in_progress: { bg: 'rgb(6 182 212 / 14%)', color: '#22d3ee', border: 'rgb(6 182 212 / 36%)', label: 'In Progress' },
  running: { bg: 'rgb(6 182 212 / 14%)', color: '#22d3ee', border: 'rgb(6 182 212 / 36%)', label: 'Running' },
  preparing: { bg: 'rgb(6 182 212 / 14%)', color: '#22d3ee', border: 'rgb(6 182 212 / 36%)', label: 'Preparing' },
  queued: { bg: 'rgb(99 102 241 / 14%)', color: '#818cf8', border: 'rgb(99 102 241 / 36%)', label: 'Queued' },
  under_review: { bg: 'rgb(99 102 241 / 14%)', color: '#818cf8', border: 'rgb(99 102 241 / 36%)', label: 'Under Review' },
  generated: { bg: 'rgb(99 102 241 / 14%)', color: '#818cf8', border: 'rgb(99 102 241 / 36%)', label: 'Generated' },

  valid_with_warnings: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Warnings' },
  warning: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Warning' },
  revision_requested: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Revision Needed' },
  awaiting_sandbox_run: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Awaiting Sandbox Run' },
  spec_only: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Spec Only' },
  partial: { bg: 'rgb(214 168 79 / 15%)', color: '#d6a84f', border: 'rgb(214 168 79 / 40%)', label: 'Partial' },

  rejected: { bg: 'rgb(239 68 68 / 14%)', color: '#fca5a5', border: 'rgb(239 68 68 / 36%)', label: 'Rejected' },
  failed: { bg: 'rgb(239 68 68 / 14%)', color: '#fca5a5', border: 'rgb(239 68 68 / 36%)', label: 'Failed' },
  invalid: { bg: 'rgb(239 68 68 / 14%)', color: '#fca5a5', border: 'rgb(239 68 68 / 36%)', label: 'Invalid' },
  timed_out: { bg: 'rgb(239 68 68 / 14%)', color: '#fca5a5', border: 'rgb(239 68 68 / 36%)', label: 'Timed Out' },
  cancelled: { bg: 'rgb(115 115 115 / 16%)', color: '#a3a3a3', border: 'rgb(115 115 115 / 35%)', label: 'Cancelled' },

  proposed: { bg: 'rgb(115 115 115 / 14%)', color: '#a3a3a3', border: 'rgb(115 115 115 / 32%)', label: 'Proposed' },
  draft: { bg: 'rgb(115 115 115 / 14%)', color: '#a3a3a3', border: 'rgb(115 115 115 / 32%)', label: 'Draft' },
  not_started: { bg: 'rgb(115 115 115 / 12%)', color: '#737373', border: 'rgb(115 115 115 / 26%)', label: 'Not Started' },
  not_run: { bg: 'rgb(115 115 115 / 12%)', color: '#737373', border: 'rgb(115 115 115 / 26%)', label: 'Not Run Yet' },
  pending: { bg: 'rgb(115 115 115 / 14%)', color: '#a3a3a3', border: 'rgb(115 115 115 / 30%)', label: 'Pending' },
}

// Pop-up dialogs render into the workspace shell (which holds the theme
// colours) instead of where they are written. The step area is a container
// query box, and such a box would otherwise trap fixed-position dialogs inside it.
export function DialogLayer({ children }) {
  if (typeof document === 'undefined') return children
  const host = document.querySelector('.research-shell') || document.body
  return createPortal(children, host)
}

export function StatusBadge({ status, label = null, tone = null, className = '' }) {
  const key = String(tone || status || 'pending').trim().toLowerCase()
  const style = SEMANTIC_STATUS_MAP[key] || {
    bg: 'var(--ws-card-inset)',
    color: 'var(--ws-text-secondary)',
    border: 'var(--ws-border)',
    label: String(status || 'Unknown').replaceAll('_', ' '),
  }
  const text = label || style.label || String(status || '').replaceAll('_', ' ')
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium tracking-tight ${className}`}
      style={{
        backgroundColor: style.bg,
        color: style.color,
        border: `1px solid ${style.border}`,
      }}
    >
      {text}
    </span>
  )
}

export function DevelopmentCard({
  title = null,
  subtitle = null,
  badge = null,
  actions = null,
  inset = false,
  className = '',
  children,
}) {
  return (
    <section
      className={`${inset ? 'ws-card-inset' : 'ws-card'} min-w-0 ${className}`}
    >
      {(title || actions || badge) && (
        <div
          className="flex flex-wrap items-start justify-between gap-3 border-b px-4 py-3"
          style={{ borderColor: 'var(--ws-border-subtle)' }}
        >
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              {title && <h3 className="text-sm font-medium ws-title">{title}</h3>}
              {badge}
            </div>
            {subtitle && <p className="mt-0.5 text-xs ws-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className="p-4">{children}</div>
    </section>
  )
}

export function StageHeader({ stageNumber, title, description, status = null, metrics = null, actions = null }) {
  return (
    <div
      className="flex flex-col gap-4 border-b pb-4 @4xl:flex-row @4xl:items-start @4xl:justify-between"
      style={{ borderColor: 'var(--ws-divider)' }}
    >
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className="inline-flex items-center rounded px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider"
            style={{
              backgroundColor: 'var(--ws-accent-soft)',
              color: '#c084fc',
              border: '1px solid var(--ws-accent-border)',
            }}
          >
            Step {stageNumber}
          </span>
          {status && <StatusBadge status={status} />}
        </div>
        <h2 className="text-lg font-medium tracking-tight ws-title">{title}</h2>
        {description && <p className="max-w-3xl text-xs leading-relaxed ws-muted">{description}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {metrics}
        {actions}
      </div>
    </div>
  )
}

export function MetricCard({ label, value, subvalue = null, accent = null }) {
  return (
    <div className="ws-card-inset px-3.5 py-2.5">
      <div className="text-[11px] font-medium ws-muted">{label}</div>
      <div
        className="mt-1 text-lg font-semibold tabular-nums"
        style={accent ? { color: accent } : { color: 'var(--ws-text)' }}
      >
        {value}
      </div>
      {subvalue && <div className="mt-0.5 text-[11px] tabular-nums ws-subtle-text">{subvalue}</div>}
    </div>
  )
}

export function MetadataRow({ label, value, copyValue = null, mono = false }) {
  const [copied, setCopied] = useState(false)

  const handleCopy = () => {
    if (!copyValue || typeof navigator === 'undefined' || !navigator.clipboard) return
    navigator.clipboard.writeText(String(copyValue)).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }

  return (
    <div className="flex items-center justify-between gap-3 py-1.5 text-xs">
      <span className="shrink-0 ws-muted">{label}</span>
      <div className="flex min-w-0 items-center gap-1.5">
        <span className={`truncate ws-title ${mono ? 'font-mono text-[11px]' : ''}`}>
          {value ?? '—'}
        </span>
        {copyValue && (
          <button
            type="button"
            onClick={handleCopy}
            title={`Copy ${label}`}
            aria-label={`Copy ${label}`}
            className="ws-btn-ghost !min-h-6 !px-1.5 !border-transparent"
          >
            {copied ? <Check size={11} className="text-emerald-400" /> : <Copy size={11} />}
          </button>
        )}
      </div>
    </div>
  )
}

export function SectionPanel({
  title,
  subtitle = null,
  badge = null,
  defaultOpen = true,
  rightSlot = null,
  children,
}) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className="ws-card-inset overflow-hidden">
      <div
        className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5"
        style={{ borderBottom: open ? '1px solid var(--ws-border-subtle)' : 'none' }}
      >
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          {open ? <ChevronDown size={14} className="shrink-0 ws-muted" /> : <ChevronRight size={14} className="shrink-0 ws-muted" />}
          <span className="text-xs font-medium ws-title">{title}</span>
          {badge}
          {subtitle && <span className="hidden truncate text-[11px] ws-subtle-text @xl:inline">{subtitle}</span>}
        </button>
        {rightSlot && <div className="flex items-center gap-2">{rightSlot}</div>}
      </div>
      {open && <div className="p-3.5">{children}</div>}
    </div>
  )
}

export function EmptyState({ icon: Icon = AlertCircle, title, description, action = null }) {
  return (
    <div className="ws-card-inset flex flex-col items-center justify-center px-6 py-8 text-center">
      <div
        className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg border"
        style={{ backgroundColor: 'var(--ws-card)', borderColor: 'var(--ws-border)' }}
      >
        <Icon size={16} className="ws-muted" />
      </div>
      <h3 className="text-sm font-medium ws-title">{title}</h3>
      {description && <p className="mt-1 max-w-md text-xs leading-relaxed ws-muted">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function LoadingState({ label = 'Loading workspace data...' }) {
  return (
    <div className="ws-card-inset flex items-center justify-center gap-2.5 px-6 py-8 text-xs ws-muted" role="status">
      <LoaderCircle size={15} className="animate-spin text-purple-400" />
      <span>{label}</span>
    </div>
  )
}

export function ErrorState({ title = 'Operation failed', message, onRetry = null }) {
  return (
    <div className="ws-alert-error flex flex-wrap items-start justify-between gap-3 rounded-lg px-4 py-3 text-xs" role="alert">
      <div className="flex items-start gap-2.5">
        <AlertCircle size={15} className="mt-0.5 shrink-0" />
        <div>
          <p className="font-medium">{title}</p>
          {message && <p className="mt-0.5 opacity-90">{message}</p>}
        </div>
      </div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
          Retry
        </button>
      )}
    </div>
  )
}

export function ApprovalPanel({
  status,
  approvedLabel = 'Researcher Approval Recorded',
  pendingLabel = 'Explicit researcher approval required before advancing',
  note = '',
  disabled = false,
  busy = false,
  onApprove = null,
  onReject = null,
  approveText = 'Approve',
  rejectText = 'Reject Proposal',
}) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3.5 py-2.5"
      style={{
        backgroundColor: status === 'approved' ? 'rgb(16 185 129 / 8%)' : 'var(--ws-card-inset)',
        borderColor: status === 'approved' ? 'rgb(16 185 129 / 32%)' : 'var(--ws-border-subtle)',
      }}
    >
      <div className="flex items-center gap-2 text-xs">
        {status === 'approved' ? (
          <CheckCircle2 size={14} className="text-emerald-400 shrink-0" />
        ) : (
          <ShieldCheck size={14} className="text-purple-400 shrink-0" />
        )}
        <div>
          <span className="font-medium ws-title">
            {status === 'approved' ? approvedLabel : pendingLabel}
          </span>
          {note && <span className="ml-2 text-[11px] ws-muted">Note: {note}</span>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {onReject && status !== 'rejected' && (
          <button
            type="button"
            disabled={disabled || busy}
            onClick={onReject}
            className="ws-btn-danger !min-h-7 px-2.5 text-[11px]"
          >
            {rejectText}
          </button>
        )}
        {onApprove && status !== 'approved' && (
          <button
            type="button"
            disabled={disabled || busy}
            onClick={onApprove}
            className="ws-btn-success !min-h-7 px-3 text-[11px]"
          >
            <Check size={12} /> {approveText}
          </button>
        )}
      </div>
    </div>
  )
}

export function VersionHistory({ versions = [], currentVersion = null, onCompare = null, onRestore = null }) {
  if (!Array.isArray(versions) || versions.length === 0) {
    return (
      <p className="text-xs ws-subtle-text">No historical versions recorded yet.</p>
    )
  }
  return (
    <div className="space-y-2">
      {versions.map((ver, idx) => {
        const verNum = ver.version_number ?? ver.version ?? idx + 1
        const isCurrent = currentVersion != null && verNum === currentVersion
        return (
          <div
            key={ver.id || verNum}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs"
            style={{
              backgroundColor: 'var(--ws-card)',
              borderColor: isCurrent ? 'var(--ws-accent-border)' : 'var(--ws-border-subtle)',
            }}
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <History size={12} className="ws-muted" />
                <span className="font-mono font-medium ws-title">v{verNum}</span>
                {isCurrent && <StatusBadge status="approved" label="Active" />}
                <span className="truncate ws-muted">
                  {ver.change_summary || ver.proposed_method || 'Recorded snapshot'}
                </span>
              </div>
              {ver.created_at && (
                <div className="mt-0.5 text-[11px] ws-subtle-text">
                  {new Date(ver.created_at).toLocaleString()}
                </div>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {onCompare && (
                <button
                  type="button"
                  onClick={() => onCompare(ver)}
                  className="ws-btn-ghost !min-h-6 px-2 text-[11px]"
                >
                  Compare
                </button>
              )}
              {onRestore && !isCurrent && (
                <button
                  type="button"
                  onClick={() => onRestore(ver)}
                  className="ws-btn-secondary !min-h-6 px-2 text-[11px]"
                >
                  Restore
                </button>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function AuditTimeline({ entries = [], limit = 10 }) {
  if (!Array.isArray(entries) || entries.length === 0) {
    return <p className="text-xs ws-subtle-text">No audit events recorded yet.</p>
  }
  const visible = entries.slice(-limit).reverse()
  return (
    <ol className="space-y-2.5">
      {visible.map((entry, idx) => (
        <li key={idx} className="flex items-start gap-2.5 text-xs">
          <Clock size={12} className="mt-1 shrink-0 ws-subtle-text" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium ws-title">
                {String(entry.action || 'event').replaceAll('_', ' ')}
              </span>
              {entry.timestamp && (
                <span className="font-mono text-[10px] tabular-nums ws-subtle-text">
                  {new Date(entry.timestamp).toLocaleTimeString()}
                </span>
              )}
            </div>
            {(entry.from_stage || entry.to_stage || entry.note) && (
              <p className="mt-0.5 text-[11px] leading-snug ws-muted">
                {entry.from_stage && entry.to_stage ? `${entry.from_stage} → ${entry.to_stage}` : ''}
                {entry.from_stage && entry.to_stage && entry.note ? ' · ' : ''}
                {entry.note || ''}
              </p>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}

export function ActionMenu({ items = [], label = 'More actions' }) {
  const [open, setOpen] = useState(false)
  const containerRef = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false)
    }
    const onClickOutside = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false)
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('mousedown', onClickOutside)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('mousedown', onClickOutside)
    }
  }, [open])

  if (!items.length) return null

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        title={label}
        onClick={() => setOpen((v) => !v)}
        className="ws-btn-ghost !min-h-7 !px-2"
      >
        <MoreHorizontal size={14} />
      </button>
      {open && (
        <div
          role="menu"
          className="ws-modal absolute right-0 z-30 mt-1.5 min-w-44 p-1 shadow-xl"
          style={{ borderColor: 'var(--ws-border-active)' }}
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => {
                setOpen(false)
                item.onClick?.()
              }}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-neutral-800 disabled:opacity-45"
              style={item.tone === 'danger' ? { color: '#fca5a5' } : { color: 'var(--ws-text)' }}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export function ConfirmationDialog({
  open,
  title,
  message,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  tone = 'danger',
  requireNote = false,
  noteLabel = 'Review note / justification',
  notePlaceholder = 'Explain reason...',
  busy = false,
  onConfirm,
  onClose,
}) {
  const [note, setNote] = useState('')

  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onClose?.()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, busy, onClose])

  if (!open) return null

  return (
    <DialogLayer>
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="dev-confirm-dialog-title"
    >
      <div className="ws-modal w-full max-w-md p-5 shadow-2xl" style={{ borderColor: 'var(--ws-border-active)' }}>
        <div className="flex items-start justify-between gap-3">
          <h3 id="dev-confirm-dialog-title" className="text-sm font-semibold ws-title">
            {title}
          </h3>
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            aria-label="Close dialog"
            className="ws-btn-ghost !min-h-7 !px-1.5 !border-transparent"
          >
            <X size={14} />
          </button>
        </div>
        <p className="mt-2 text-xs leading-relaxed ws-muted">{message}</p>

        {requireNote && (
          <div className="mt-3">
            <label className="ws-label">{noteLabel}</label>
            <textarea
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={notePlaceholder}
              className="ws-textarea text-xs"
            />
          </div>
        )}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button type="button" disabled={busy} onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={busy || (requireNote && !note.trim())}
            onClick={() => {
              onConfirm?.(note.trim())
              setNote('')
            }}
            className={`${tone === 'danger' ? 'ws-btn-danger' : tone === 'success' ? 'ws-btn-success' : 'ws-btn-primary'} px-3.5 py-1.5 text-xs`}
          >
            {busy ? <LoaderCircle size={13} className="animate-spin" /> : null}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
    </DialogLayer>
  )
}
