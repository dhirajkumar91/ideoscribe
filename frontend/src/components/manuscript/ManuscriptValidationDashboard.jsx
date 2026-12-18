export default function ManuscriptValidationDashboard({
  manuscript,
  claims = [],
  citationReport,
  staleness,
  onApprove,
  onReject,
  busy = false,
}) {
  const unsupportedCount = claims.filter((c) => c.validation_status === 'unsupported' || c.validation_status === 'conflicting_evidence').length

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">Validation & Researcher Approval Gate</h4>
          <p className="text-[11px] ws-muted">
            Status: <span className="font-semibold ws-title">{manuscript?.status}</span> | Unsupported/Conflicting claims: {unsupportedCount}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={busy || unsupportedCount > 0}
            onClick={() => onApprove(Boolean(staleness?.is_outdated))}
            className="ws-btn-primary px-3 py-1.5 text-xs"
          >
            Approve Manuscript Version
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onReject('Requested revision during researcher validation review.')}
            className="ws-btn-secondary px-3 py-1.5 text-xs"
            style={{ color: 'var(--ws-error)', borderColor: 'color-mix(in srgb, var(--ws-error) 35%, transparent)' }}
          >
            Request Revision
          </button>
        </div>
      </div>

      {citationReport?.unresolved_keys?.length > 0 && (
        <div className="ws-alert-error">
          Resolve citation keys before approval: {citationReport.unresolved_keys.join(', ')}
        </div>
      )}
      {unsupportedCount > 0 && (
        <div className="ws-alert-error">
          Approval blocked until {unsupportedCount} unsupported or conflicting claim(s) are edited or resolved.
        </div>
      )}
    </div>
  )
}
