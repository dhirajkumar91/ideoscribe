export default function OptimizationTrialTable({ trials }) {
  if (!trials || trials.length === 0) {
    return <p className="text-xs ws-muted">No HPO trials planned yet.</p>
  }

  return (
    <div className="overflow-x-auto text-xs">
      <table className="w-full text-left">
        <thead>
          <tr className="border-b ws-border-subtle ws-muted">
            <th className="py-2 pr-3">Trial</th>
            <th className="py-2 pr-3">Status</th>
            <th className="py-2 pr-3">Epochs (Bracket)</th>
            <th className="py-2 pr-3">Objective Value</th>
            <th className="py-2">Parameters</th>
          </tr>
        </thead>
        <tbody>
          {trials.map((t) => (
            <tr key={t.id} className="border-b ws-border-subtle ws-title">
              <td className="py-2 pr-3 font-medium">#{t.trial_number}</td>
              <td className="py-2 pr-3">{t.status}</td>
              <td className="py-2 pr-3">{t.rung_epoch_limit} (B{t.bracket})</td>
              <td className="py-2 pr-3 font-mono">
                {t.objective_value != null ? Number(t.objective_value).toFixed(4) : 'Pending'}
              </td>
              <td className="py-2 font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>{JSON.stringify(t.params)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
