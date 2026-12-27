import { ShieldAlert } from 'lucide-react'

export default function RobustnessEvaluationPanel({ robustnessEvaluations }) {
  return (
    <section className="ws-card p-5 space-y-3 text-xs">
      <div className="flex items-center gap-2">
        <ShieldAlert size={15} style={{ color: 'var(--ws-warning)' }} />
        <h3 className="text-sm font-semibold ws-title">Robustness: does it hold up under noise and changes? ({robustnessEvaluations.length})</h3>
      </div>

      {robustnessEvaluations.length === 0 ? (
        <p className="rounded-lg border border-dashed ws-border p-3 ws-muted">
          No controlled perturbation stress evaluations recorded yet. Original source datasets remain immutable.
        </p>
      ) : (
        <div className="space-y-2">
          {robustnessEvaluations.map((rb) => (
            <div key={rb.id} className="ws-card-inset p-3 space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold ws-title">{rb.transformation_id} ({rb.domain_id})</span>
                <span className="ws-muted">severity={rb.severity_level} · seed={rb.random_seed}</span>
              </div>
              <div className="flex flex-wrap gap-3 font-mono text-[11px] ws-muted">
                {Object.entries(rb.degradation_deltas || {}).map(([metric, delta]) => (
                  <span key={metric}>
                    {metric}: base={Number(rb.baseline_metrics?.[metric] ?? 0).toFixed(4)} → pert={Number(rb.perturbed_metrics?.[metric] ?? 0).toFixed(4)} (Δ {Number(delta).toFixed(4)})
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
