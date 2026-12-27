import { AlertTriangle, Layers } from 'lucide-react'

export default function AblationStudyDashboard({ studies }) {
  return (
    <section className="ws-card p-5 space-y-3 text-xs">
      <div className="flex items-center gap-2">
        <Layers size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Ablation studies: what happens if you remove a part ({studies.length})</h3>
      </div>

      {studies.length === 0 ? (
        <p className="rounded-lg border border-dashed ws-border p-3 ws-muted">
          No ablation studies created for this experiment yet.
        </p>
      ) : (
        <div className="space-y-3">
          {studies.map((study) => (
            <div key={study.id} className="ws-card-inset p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold ws-title">{study.name}</span>
                <span className="ws-muted">
                  target: {study.target_metric} (baseline={study.baseline_metric_value ?? '—'})
                </span>
              </div>
              {study.warnings?.length > 0 && (
                <p className="flex items-center gap-1.5" style={{ color: 'var(--ws-warning)' }}>
                  <AlertTriangle size={12} /> {study.warnings.join(' ')}
                </p>
              )}
              <div className="space-y-1.5">
                {(study.variants || []).map((v) => (
                  <div key={v.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border ws-border-subtle px-2.5 py-1.5">
                    <div>
                      <span className="font-medium ws-title">{v.variant_name}</span>
                      <span className="ml-2 ws-muted">removed: {(v.removed_components || []).join(', ') || 'none'}</span>
                    </div>
                    <div className="font-mono ws-title">
                      {v.target_metric_value ?? '—'} (Δ {v.delta_vs_baseline != null ? Number(v.delta_vs_baseline).toFixed(4) : '—'})
                      {!v.controlled_comparison && <span className="ml-2" style={{ color: 'var(--ws-warning)' }}>[confounded]</span>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
