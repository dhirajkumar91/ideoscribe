export default function ClaimValidationPanel({ claims = [], onValidateClaims, validating = false }) {
  const counts = claims.reduce((acc, c) => {
    acc[c.validation_status] = (acc[c.validation_status] || 0) + 1
    return acc
  }, {})

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">Fact check: is every claim backed by evidence?</h4>
          <p className="text-[11px] ws-muted">
            Supported: {counts.supported || 0} | Unsupported: {counts.unsupported || 0} | Conflicting: {counts.conflicting_evidence || 0} | Review: {counts.requires_researcher_review || 0}
          </p>
        </div>
        <button
          type="button"
          disabled={validating}
          onClick={onValidateClaims}
          className="ws-btn-primary px-2.5 py-1 text-xs"
        >
          {validating ? 'Validating...' : 'Validate All Claims'}
        </button>
      </div>

      {!claims.length ? (
        <div className="ws-muted">Run validation after drafting sections to trace claims against verified evidence.</div>
      ) : (
        <div className="ws-scrollbar max-h-72 space-y-2 overflow-auto pr-1">
          {claims.map((cl) => {
            const flagged = cl.validation_status === 'unsupported' || cl.validation_status === 'conflicting_evidence'
            return (
              <div
                key={cl.id}
                className={
                  flagged
                    ? 'ws-alert-error p-2.5'
                    : cl.validation_status === 'supported'
                    ? 'ws-alert-success p-2.5'
                    : 'ws-alert-warning p-2.5'
                }
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase ws-muted">{cl.claim_type}</span>
                  <span className="ws-badge text-[10px] font-semibold">
                    {cl.validation_status}
                  </span>
                </div>
                <p className="mt-1 ws-title">{cl.claim_text}</p>
                {cl.explanation && <p className="mt-1 text-[11px] ws-muted">{cl.explanation}</p>}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
