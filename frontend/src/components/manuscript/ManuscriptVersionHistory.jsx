export default function ManuscriptVersionHistory({ versions = [], currentVersionId, onRestore, busy = false }) {
  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <h4 className="text-sm font-semibold ws-title">Immutable Version History</h4>
      {!versions.length ? (
        <div className="ws-muted">No immutable snapshots created yet. Drafts and approvals create version snapshots automatically.</div>
      ) : (
        <div className="space-y-2">
          {versions.map((v) => (
            <div key={v.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-2.5">
              <div>
                <div className="font-medium ws-title">
                  v{v.version_number} — {v.status_at_snapshot}
                  {v.id === currentVersionId && (
                    <span
                      className="ml-2 rounded-full px-2 py-0.5 text-[10px] font-medium"
                      style={{ backgroundColor: 'color-mix(in srgb, var(--ws-success) 16%, transparent)', color: 'var(--ws-success)' }}
                    >
                      Current
                    </span>
                  )}
                </div>
                <div className="text-[11px] ws-muted">{v.change_summary} | SHA256: {v.content_checksum?.slice(0, 12)}</div>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => onRestore(v.id)}
                className="ws-btn-secondary px-2.5 py-1 text-[11px]"
              >
                Restore as New Version
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
