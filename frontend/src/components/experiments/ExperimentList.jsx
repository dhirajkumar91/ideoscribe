import { FlaskConical, Plus } from 'lucide-react'
import { statusBadgeClass } from './experimentUiUtils'

export default function ExperimentList({
  experiments,
  selectedExperimentId,
  compareIds,
  onSelect,
  onToggleCompare,
  onCreateClick,
  loading,
}) {
  return (
    <section className="ws-panel flex min-h-0 flex-col border-b ws-border-subtle lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between border-b ws-border-subtle px-4 py-3">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide ws-muted">
          <FlaskConical size={14} style={{ color: 'var(--ws-accent)' }} />
          Experiments ({experiments.length})
        </div>
        <button
          type="button"
          onClick={onCreateClick}
          className="ws-btn-primary inline-flex !min-h-7 items-center gap-1 px-2.5 text-xs"
        >
          <Plus size={13} /> New
        </button>
      </div>

      <div className="ws-scrollbar min-h-0 flex-1 space-y-2 overflow-y-auto p-2.5">
        {loading ? (
          <p className="p-4 text-xs ws-muted">Loading project experiments…</p>
        ) : experiments.length === 0 ? (
          <div className="p-4 text-center">
            <p className="text-sm font-medium ws-title">No experiments yet</p>
            <p className="mt-1 text-xs leading-5 ws-muted">
              Create your first controlled experiment from approved hypothesis, model, dataset split, and environment records.
            </p>
          </div>
        ) : (
          experiments.map((exp) => {
            const active = exp.id === selectedExperimentId
            const checked = compareIds.includes(exp.id)
            return (
              <div
                key={exp.id}
                className="ws-card-inset p-3 transition hover:border-[var(--ws-border)]"
                style={active ? { borderColor: 'var(--ws-accent-border)', backgroundColor: 'var(--ws-accent-soft)' } : undefined}
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelect(exp.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <p className="truncate text-sm font-medium ws-title">{exp.name}</p>
                    <p className="mt-0.5 line-clamp-2 text-xs ws-muted">{exp.research_objective}</p>
                  </button>
                  <label className="flex items-center gap-1 text-[11px] ws-muted" title="Include in comparison">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => onToggleCompare(exp.id)}
                      className="ws-checkbox rounded"
                    />
                  </label>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className={`rounded-full border px-2 py-0.5 font-medium ${statusBadgeClass(exp.status)}`}>
                    {exp.status}
                  </span>
                  <span className="ws-badge rounded-full px-2 py-0.5">
                    {exp.framework}
                  </span>
                </div>
              </div>
            )
          })
        )}
      </div>
    </section>
  )
}
