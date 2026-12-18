import { Check, Lightbulb, X } from 'lucide-react'

export default function OptimizationProposalCard({
  proposal,
  onApprove,
  onReject,
}) {
  return (
    <article className="ws-card-inset p-3.5 text-xs space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Lightbulb size={14} style={{ color: 'var(--ws-warning)' }} />
          <h4 className="font-semibold ws-title">{proposal.title}</h4>
          <span className="ws-badge-accent text-[10px]">{proposal.category}</span>
        </div>
        <span className="ws-badge text-[11px]">
          {proposal.approval_status}
        </span>
      </div>

      <p className="ws-title">
        <span className="font-semibold" style={{ color: 'var(--ws-warning)' }}>Hypothesis (untested):</span> {proposal.expected_effect_hypothesis}
      </p>
      <p className="ws-muted">{proposal.reasoning}</p>
      <p className="font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>Proposed change: {JSON.stringify(proposal.proposed_change)}</p>

      {proposal.approval_status === 'pending' && (
        <div className="flex items-center gap-2 pt-1">
          <button
            type="button"
            onClick={() => onApprove(proposal.id)}
            className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
            style={{ color: 'var(--ws-success)', borderColor: 'color-mix(in srgb, var(--ws-success) 40%, transparent)' }}
          >
            <Check size={12} /> Approve & Version Config
          </button>
          <button
            type="button"
            onClick={() => onReject(proposal.id)}
            className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
            style={{ color: 'var(--ws-error)', borderColor: 'color-mix(in srgb, var(--ws-error) 35%, transparent)' }}
          >
            <X size={12} /> Reject
          </button>
        </div>
      )}
    </article>
  )
}
