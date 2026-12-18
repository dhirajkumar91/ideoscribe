import { AlertTriangle, GitCompareArrows } from 'lucide-react'

export default function ExperimentComparisonView({
  compareIds,
  comparisonResult,
  onRunComparison,
  comparing,
}) {
  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <GitCompareArrows size={15} style={{ color: 'var(--ws-accent)' }} />
          <h3 className="text-sm font-semibold ws-title">Descriptive Experiment Comparison</h3>
        </div>
        <button
          type="button"
          onClick={onRunComparison}
          disabled={compareIds.length < 2 || comparing}
          className="ws-btn-primary px-3 text-xs"
        >
          {comparing ? 'Comparing…' : `Compare Selected (${compareIds.length})`}
        </button>
      </div>

      {!comparisonResult ? (
        <p className="text-xs ws-muted">
          Select two or more experiments from the sidebar list to compare configurations, dataset splits, durations, and measured metrics without automated ranking.
        </p>
      ) : (
        <div className="space-y-3 text-xs">
          {comparisonResult.compatibility_warnings?.length > 0 && (
            <div className="ws-alert-warning space-y-1 rounded-lg p-3">
              <p className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle size={14} /> Incompatible Evaluation Conditions Detected
              </p>
              {comparisonResult.compatibility_warnings.map((w) => <p key={w}>• {w}</p>)}
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr className="border-b ws-border-subtle ws-muted">
                  <th className="py-2 pr-3 font-medium">Experiment</th>
                  <th className="py-2 pr-3 font-medium">Run / Status</th>
                  <th className="py-2 pr-3 font-medium">Config v</th>
                  <th className="py-2 pr-3 font-medium">Optimizer / LR</th>
                  <th className="py-2 pr-3 font-medium">Seed</th>
                  <th className="py-2 font-medium">Duration</th>
                </tr>
              </thead>
              <tbody>
                {comparisonResult.targets.map((row) => (
                  <tr key={row.run_id || row.experiment_id} className="border-b ws-border-subtle ws-title">
                    <td className="py-2 pr-3 font-medium">{row.experiment_name}</td>
                    <td className="py-2 pr-3">{row.run_number ? `RUN-${row.run_number}` : 'No runs'} ({row.status})</td>
                    <td className="py-2 pr-3">v{row.config_version_number ?? '—'}</td>
                    <td className="py-2 pr-3">{row.optimizer} / {row.learning_rate}</td>
                    <td className="py-2 pr-3">{row.random_seed}</td>
                    <td className="py-2">{row.duration_seconds != null ? `${row.duration_seconds}s` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {comparisonResult.metric_matrix?.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b ws-border-subtle ws-muted">
                    <th className="py-2 pr-3 font-medium">Metric (Split)</th>
                    {comparisonResult.targets.map((t) => (
                      <th key={t.run_id || t.experiment_id} className="py-2 pr-3 font-medium">{t.experiment_name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {comparisonResult.metric_matrix.map((row) => (
                    <tr key={`${row.metric_name}:${row.dataset_split}`} className="border-b ws-border-subtle ws-title">
                      <td className="py-2 pr-3 font-medium">{row.metric_name} ({row.dataset_split || 'n/a'})</td>
                      {comparisonResult.targets.map((t) => {
                        const cell = row.values_by_target[t.run_id || t.experiment_id]
                        return (
                          <td key={t.run_id || t.experiment_id} className="py-2 pr-3 font-mono">
                            {cell ? `${cell.value}${cell.unit ? ` ${cell.unit}` : ''}` : 'Missing'}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="ws-muted">No shared or recorded metrics found across the selected runs.</p>
          )}
        </div>
      )}
    </section>
  )
}
