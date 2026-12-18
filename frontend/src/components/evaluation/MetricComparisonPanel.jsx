import { AlertTriangle } from 'lucide-react'

export default function MetricComparisonPanel({ comparison }) {
  if (!comparison) {
    return (
      <section className="ws-card-inset p-4 text-xs ws-muted">
        Select compatible evaluations or published baselines to compare measured metrics.
      </section>
    )
  }

  return (
    <section className="ws-card-inset space-y-3 p-4 text-xs">
      <h3 className="text-sm font-semibold ws-title">Baseline &amp; Benchmark Comparison</h3>

      {comparison.compatibility_warnings?.length > 0 && (
        <div className="ws-alert-warning space-y-1 rounded-lg p-3">
          <p className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle size={13} /> Compatibility Warnings
          </p>
          {comparison.compatibility_warnings.map((w) => <p key={w}>• {w}</p>)}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr className="border-b ws-border-subtle ws-muted">
              <th className="py-2 pr-3 font-medium">Metric</th>
              {(comparison.targets || []).map((t) => (
                <th key={t.target_id} className="py-2 pr-3 font-medium">
                  {t.label} <span className="font-normal ws-subtle-text">({t.split_name})</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(comparison.metric_matrix || []).map((row) => (
              <tr key={row.metric_name} className="border-b ws-border-subtle ws-title">
                <td className="py-2 pr-3 font-medium">{row.metric_name}</td>
                {(comparison.targets || []).map((t) => {
                  const cell = row.values_by_target?.[t.target_id]
                  return (
                    <td key={t.target_id} className="py-2 pr-3 font-mono">
                      {cell ? Number(cell.value).toFixed(4) : 'Missing'}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
