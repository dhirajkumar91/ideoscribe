import { Award, ShieldCheck } from 'lucide-react'

export default function MetricResultsPanel({
  evaluation,
  onVerify,
  verificationResult,
}) {
  if (!evaluation) {
    return (
      <section className="ws-card p-4 text-xs ws-muted">
        No verified evaluation computed yet for this run. Select a completed run with a prediction artifact above.
      </section>
    )
  }

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Award size={15} style={{ color: 'var(--ws-success)' }} />
          <h3 className="text-sm font-semibold ws-title">Verified Evaluation Metrics</h3>
          <span
            className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
              evaluation.is_final_test_evaluation ? 'ws-alert-warning' : 'ws-badge-accent'
            }`}
          >
            split: {evaluation.split_name}{evaluation.is_final_test_evaluation ? ' (FINAL TEST)' : ''}
          </span>
          <span className="text-[11px] ws-muted">n = {evaluation.sample_count} samples</span>
        </div>
        {onVerify && (
          <button
            type="button"
            onClick={() => onVerify(evaluation.id)}
            className="ws-btn-secondary inline-flex !min-h-7 items-center gap-1 px-2.5 text-[11px] font-medium"
          >
            <ShieldCheck size={12} style={{ color: 'var(--ws-success)' }} /> Verify Artifact Integrity
          </button>
        )}
      </div>

      {verificationResult && (
        <p className={`${verificationResult.verified ? 'ws-alert-success' : 'ws-alert-error'} rounded-lg px-3 py-1.5 text-xs`}>
          {verificationResult.verified ? 'Artifact checksums and per-sample records verified cleanly.' : `Verification failed: ${verificationResult.mismatches?.join('; ')}`}
        </p>
      )}

      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        {(evaluation.metrics || []).map((m) => (
          <div key={m.id || m.metric_name} className="ws-card-inset p-3">
            <p className="text-[11px] uppercase tracking-wide ws-muted">{m.metric_name}</p>
            <p className="mt-1 font-mono text-lg font-semibold ws-title">
              {Number.isFinite(m.metric_value) ? Number(m.metric_value).toFixed(4) : '—'}
              {m.unit ? <span className="ml-1 text-xs font-normal ws-muted">{m.unit}</span> : null}
            </p>
            <p className="mt-1 text-[10px] ws-subtle-text">
              def: {m.definition_version} · n={m.sample_count}
            </p>
          </div>
        ))}
      </div>
    </section>
  )
}
