export default function EvidenceExplorer({
  manuscript,
  coverage,
  records = [],
  staleness,
  onRefreshEvidence,
  refreshing = false,
}) {
  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">Evidence Explorer & Coverage</h4>
          <p className="text-[11px] ws-muted">
            Verified: {coverage?.verified_records ?? 0} | Unverified: {coverage?.unverified_records ?? 0} | Conflicting: {coverage?.conflicting_records ?? 0}
          </p>
        </div>
        <button
          type="button"
          disabled={refreshing || !manuscript}
          onClick={onRefreshEvidence}
          className="ws-btn-secondary px-2.5 py-1 text-xs"
        >
          {refreshing ? 'Refreshing...' : 'Refresh Snapshot'}
        </button>
      </div>

      {staleness?.is_outdated && (
        <div className="ws-alert-warning">
          {staleness.message}
        </div>
      )}

      {coverage?.categories_missing?.length > 0 && (
        <div className="ws-card-inset p-2.5 ws-muted">
          <span className="font-semibold ws-title">Missing evidence categories: </span>
          {coverage.categories_missing.join(', ')}
        </div>
      )}

      {!records.length ? (
        <div className="ws-muted">No project evidence records collected yet for this manuscript.</div>
      ) : (
        <div className="ws-scrollbar max-h-64 space-y-2 overflow-auto pr-1">
          {records.map((rec) => (
            <div key={rec.evidence_id} className="ws-card-inset p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>{rec.evidence_id}</span>
                <div className="flex gap-1.5">
                  <span className="ws-badge text-[10px]">{rec.origin}</span>
                  <span
                    className="rounded-full px-2 py-0.5 text-[10px] font-medium"
                    style={
                      rec.verification_status === 'verified'
                        ? { backgroundColor: 'color-mix(in srgb, var(--ws-success) 16%, transparent)', color: 'var(--ws-success)' }
                        : rec.verification_status === 'conflicting' || rec.verification_status === 'failed'
                        ? { backgroundColor: 'color-mix(in srgb, var(--ws-error) 16%, transparent)', color: 'var(--ws-error)' }
                        : { backgroundColor: 'color-mix(in srgb, var(--ws-warning) 16%, transparent)', color: 'var(--ws-warning)' }
                    }
                  >
                    {rec.verification_status}
                  </span>
                </div>
              </div>
              <p className="mt-1 ws-title">{rec.content_summary}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
