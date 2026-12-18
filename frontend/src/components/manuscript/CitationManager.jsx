export default function CitationManager({
  citations = [],
  validationReport,
  citationStyle = 'IEEE',
  onValidateCitations,
  validating = false,
}) {
  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">Citation & Reference Manager ({citationStyle})</h4>
          <p className="text-[11px] ws-muted">
            Total: {citations.length} | Missing metadata never invented automatically.
          </p>
        </div>
        <button
          type="button"
          disabled={validating}
          onClick={() => onValidateCitations()}
          className="ws-btn-secondary px-2.5 py-1 text-xs"
        >
          {validating ? 'Validating...' : 'Validate Citations & Numbering'}
        </button>
      </div>

      {validationReport?.unresolved_keys?.length > 0 && (
        <div className="ws-alert-error">
          Unresolved in-text keys: {validationReport.unresolved_keys.join(', ')}
        </div>
      )}
      {validationReport?.uncited_keys?.length > 0 && (
        <div className="ws-alert-warning">
          Uncited bibliography entries: {validationReport.uncited_keys.join(', ')}
        </div>
      )}
      {validationReport?.duplicates?.length > 0 && (
        <div className="ws-alert-warning">
          Duplicate references detected: {validationReport.duplicates.length}
        </div>
      )}

      {!citations.length ? (
        <div className="ws-muted">No project papers linked yet.</div>
      ) : (
        <div className="space-y-2">
          {citations.map((c) => (
            <div key={c.id || c.citation_key} className="ws-card-inset p-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono" style={{ color: 'var(--ws-accent)' }}>[{c.citation_key}]</span>
                <div className="flex gap-1.5">
                  <span className="ws-badge text-[10px]">
                    {c.verification_status}
                  </span>
                  {c.missing_fields?.length > 0 && (
                    <span
                      className="rounded-full px-2 py-0.5 text-[10px] font-medium"
                      style={{ backgroundColor: 'color-mix(in srgb, var(--ws-warning) 16%, transparent)', color: 'var(--ws-warning)' }}
                    >
                      Missing: {c.missing_fields.join(', ')}
                    </span>
                  )}
                </div>
              </div>
              <p className="mt-1 ws-title">{c.formatted_reference}</p>
              {c.doi && <div className="mt-1 text-[11px] ws-muted">DOI: {c.doi}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
