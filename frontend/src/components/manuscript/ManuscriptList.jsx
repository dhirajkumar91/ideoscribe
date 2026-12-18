export default function ManuscriptList({ manuscripts = [], selectedId, onSelect }) {
  if (!manuscripts.length) {
    return (
      <div className="rounded-xl border border-dashed ws-border p-4 text-xs ws-muted" style={{ backgroundColor: 'var(--ws-panel)' }}>
        No manuscripts created for this project yet. Use &ldquo;New Manuscript&rdquo; to begin drafting from verified evidence.
      </div>
    )
  }
  return (
    <div className="space-y-2">
      {manuscripts.map((m) => {
        const active = m.id === selectedId
        return (
          <button
            key={m.id}
            type="button"
            onClick={() => onSelect(m.id)}
            className={`w-full rounded-xl border p-3 text-left transition ${
              active ? 'ws-card ws-title' : 'ws-card-inset ws-muted'
            }`}
            style={
              active
                ? {
                    borderColor: 'var(--ws-accent)',
                    backgroundColor: 'var(--ws-accent-subtle)',
                  }
                : undefined
            }
          >
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-sm font-medium ws-title">{m.title}</span>
              <span className={active ? 'ws-badge-accent shrink-0 uppercase tracking-wide text-[10px]' : 'ws-badge shrink-0 uppercase tracking-wide text-[10px]'}>
                {m.status}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap gap-2 text-[11px] ws-muted">
              <span>{m.manuscript_type}</span>
              <span>{m.citation_style}</span>
              {m.target_venue && <span>{m.target_venue}</span>}
            </div>
          </button>
        )
      })}
    </div>
  )
}
