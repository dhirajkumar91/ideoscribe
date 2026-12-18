export default function ConfidenceIntervalChart({
  candidateCi,
  diffCi,
  metricName,
}) {
  if (!diffCi && !candidateCi) {
    return (
      <div className="rounded-lg border border-dashed ws-border p-3 text-xs ws-muted">
        No confidence interval computed yet.
      </div>
    )
  }

  const active = diffCi || candidateCi
  const lo = Number(active.lower)
  const est = Number(active.estimate)
  const hi = Number(active.upper)
  const minBound = Math.min(lo, 0, est)
  const maxBound = Math.max(hi, 0, est)
  const span = Math.max(1e-6, maxBound - minBound)
  const pct = (v) => `${Math.max(0, Math.min(100, ((v - minBound) / span) * 100)).toFixed(1)}%`

  return (
    <div className="ws-card-inset p-3 text-xs space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold ws-title">
          {diffCi ? `Difference CI (${metricName})` : `Estimate CI (${metricName})`}
        </span>
        <span className="font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>
          {est.toFixed(4)} [{lo.toFixed(4)}, {hi.toFixed(4)}] ({active.method})
        </span>
      </div>
      <div className="relative h-6 rounded px-2 border ws-border-subtle" style={{ backgroundColor: 'var(--ws-input)' }}>
        <div
          className="absolute top-2.5 h-1 rounded"
          style={{ left: pct(lo), width: `calc(${pct(hi)} - ${pct(lo)})`, backgroundColor: 'var(--ws-accent-muted)', opacity: 0.9 }}
        />
        <div
          className="absolute top-1.5 h-3 w-1.5 -translate-x-1/2 rounded"
          style={{ left: pct(est), backgroundColor: 'var(--ws-accent)' }}
        />
      </div>
    </div>
  )
}
