import { useState } from 'react'
import { ChevronRight, FileText, Lock, ShieldCheck, X } from 'lucide-react'
import { AuditTimeline, MetadataRow, SectionPanel, StatusBadge } from './ui/DevPrimitives'
import { validateProvenanceLinkage } from '../../utils/gapDevelopment'

export default function SnapshotContextDrawer({ workspace, snapMeta, open, onToggle }) {
  const [showFullDigest, setShowFullDigest] = useState(false)

  if (!workspace) return null

  const artifacts = workspace.artifacts || {}
  const provenanceChecks = [
    { label: 'Hypotheses', items: artifacts.hypotheses || [] },
    { label: 'Solutions', items: artifacts.solution_designs || [] },
    { label: 'Methodologies', items: artifacts.methodologies || [] },
    { label: 'Models', items: artifacts.model_designs || [] },
    { label: 'Code Projects', items: artifacts.code_projects || [] },
    { label: 'Experiments', items: artifacts.experiments || [] },
  ]

  if (!open) {
    return (
      <div className="@5xl:sticky @5xl:top-4">
        <button
          type="button"
          onClick={onToggle}
          className="ws-btn-secondary w-full justify-between px-3 py-2 text-xs @5xl:w-auto"
          title="Show your confirmed gap"
        >
          <span className="flex items-center gap-2">
            <ShieldCheck size={14} className="text-emerald-400" />
            <span>Your confirmed gap</span>
          </span>
          <ChevronRight size={14} />
        </button>
      </div>
    )
  }

  return (
    <aside
      aria-label="Your confirmed gap"
      className="ws-panel flex w-full shrink-0 flex-col gap-3 rounded-xl border p-4 @5xl:w-80"
      style={{ borderColor: 'var(--ws-border-subtle)' }}
    >
      <div className="flex items-center justify-between gap-2 border-b pb-2.5" style={{ borderColor: 'var(--ws-divider)' }}>
        <div className="flex items-center gap-2">
          <Lock size={13} className="text-emerald-400" />
          <span className="text-xs font-medium ws-title">Your confirmed gap</span>
        </div>
        <div className="flex items-center gap-1.5">
          <StatusBadge status="verified" />
          <button
            type="button"
            onClick={onToggle}
            aria-label="Collapse context panel"
            title="Collapse context panel"
            className="ws-btn-ghost !min-h-6 !px-1.5 !border-transparent"
          >
            <X size={13} />
          </button>
        </div>
      </div>

      <SectionPanel title="The gap and its evidence" defaultOpen>
        <div className="space-y-2.5 text-xs">
          <div>
            <p className="text-[11px] font-medium ws-muted">Gap Statement</p>
            <p className="mt-0.5 leading-relaxed ws-title">{snapMeta.description || '—'}</p>
          </div>
          {snapMeta.researchQuestion && (
            <div>
              <p className="text-[11px] font-medium ws-muted">Research Question</p>
              <p className="mt-0.5 leading-relaxed ws-title">{snapMeta.researchQuestion}</p>
            </div>
          )}
          {snapMeta.whyItMatters && (
            <div>
              <p className="text-[11px] font-medium ws-muted">Significance</p>
              <p className="mt-0.5 leading-relaxed ws-muted">{snapMeta.whyItMatters}</p>
            </div>
          )}
          <div className="grid grid-cols-2 gap-2 pt-1">
            <div className="ws-card px-2.5 py-2">
              <div className="text-[10px] ws-muted">Supporting</div>
              <div className="mt-0.5 text-sm font-semibold tabular-nums text-emerald-400">
                {snapMeta.supportingEvidence.length}
              </div>
            </div>
            <div className="ws-card px-2.5 py-2">
              <div className="text-[10px] ws-muted">Contradicting</div>
              <div className="mt-0.5 text-sm font-semibold tabular-nums text-amber-400">
                {snapMeta.contradictingEvidence.length}
              </div>
            </div>
          </div>
          {snapMeta.relatedPapers.length > 0 && (
            <div>
              <p className="text-[11px] font-medium ws-muted">Originating Papers ({snapMeta.relatedPapers.length})</p>
              <ul className="mt-1 space-y-1">
                {snapMeta.relatedPapers.slice(0, 5).map((p, idx) => (
                  <li key={idx} className="flex items-center gap-1.5 truncate text-[11px] ws-muted">
                    <FileText size={11} className="shrink-0 ws-subtle-text" />
                    <span className="truncate">{typeof p === 'string' ? p : p.title || p.document_name}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {snapMeta.knownLimitations.length > 0 && (
            <div>
              <p className="text-[11px] font-medium ws-muted">Known limitations</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] ws-muted">
                {snapMeta.knownLimitations.slice(0, 4).map((lim, idx) => (
                  <li key={idx}>{lim}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </SectionPanel>

      <SectionPanel title="Technical details" defaultOpen={false}>
        <div className="space-y-0.5 divide-y" style={{ borderColor: 'var(--ws-divider)' }}>
          <MetadataRow label="Version" value={snapMeta.snapshotVersion} mono />
          <MetadataRow
            label="Locked version ID"
            value={snapMeta.snapshotId ? `${snapMeta.snapshotId.slice(0, 8)}...${snapMeta.snapshotId.slice(-4)}` : '—'}
            copyValue={snapMeta.snapshotId}
            mono
          />
          <MetadataRow
            label="Checksum"
            value={
              showFullDigest || !snapMeta.snapshotDigest
                ? snapMeta.snapshotDigest || '—'
                : `${snapMeta.snapshotDigest.slice(0, 12)}...`
            }
            copyValue={snapMeta.snapshotDigest}
            mono
          />
          <MetadataRow
            label="Confirmed on"
            value={snapMeta.approvedAt ? new Date(snapMeta.approvedAt).toLocaleDateString() : 'Recorded'}
          />
          <MetadataRow label="Confirmed by" value={snapMeta.approvedBy || 'Researcher'} />
        </div>

        {snapMeta.snapshotDigest && (
          <button
            type="button"
            onClick={() => setShowFullDigest((v) => !v)}
            className="text-left text-[11px] ws-subtle-text hover:underline"
          >
            {showFullDigest ? 'Compact digest view' : 'Expand full checksum'}
          </button>
        )}
      </SectionPanel>

      <SectionPanel title="Link check (technical)" defaultOpen={false}>
        <div className="space-y-1.5">
          {provenanceChecks.map((group) => {
            const validCount = group.items.filter((item) => validateProvenanceLinkage(item, workspace)).length
            return (
              <div key={group.label} className="flex items-center justify-between text-xs">
                <span className="ws-muted">{group.label}</span>
                <span className="font-mono text-[11px] tabular-nums ws-title">
                  {validCount}/{group.items.length} bound
                </span>
              </div>
            )
          })}
        </div>
      </SectionPanel>

      <SectionPanel title={`Audit Timeline (${(workspace.stage_history || []).length})`} defaultOpen={false}>
        <AuditTimeline entries={workspace.stage_history || []} limit={12} />
      </SectionPanel>
    </aside>
  )
}
