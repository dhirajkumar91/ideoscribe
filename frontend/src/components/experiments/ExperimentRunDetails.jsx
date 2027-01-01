import { Terminal } from 'lucide-react'
import { statusBadgeClass } from './experimentUiUtils'

export default function ExperimentRunDetails({
  run,
  logs,
  logsError = '',
  onRefreshRun,
}) {
  if (!run) {
    return (
      <section className="ws-card p-4 text-xs ws-muted">
        Select a run to inspect its live execution status, job provenance, and logs.
      </section>
    )
  }

  const job = run.execution_job || {}

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold ws-title">Run {run.run_number} details</h3>
          <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusBadgeClass(run.status)}`}>
            {run.status}
          </span>
        </div>
        <button
          type="button"
          onClick={() => onRefreshRun(run.id)}
          className="ws-btn-secondary !min-h-7 px-2.5 text-[11px] font-medium"
        >
          Refresh Status
        </button>
      </div>

      <dl className="grid gap-2 text-xs sm:grid-cols-3">
        <div className="ws-card-inset p-2.5">
          <dt className="ws-muted">Execution Job ID</dt>
          <dd className="mt-0.5 truncate font-mono ws-title">{run.execution_job_id}</dd>
        </div>
        <div className="ws-card-inset p-2.5">
          <dt className="ws-muted">Duration / Exit Code</dt>
          <dd className="mt-0.5 ws-title">
            {job.duration_seconds != null ? `${job.duration_seconds}s` : 'Pending'} · exit {job.exit_code ?? '—'}
          </dd>
        </div>
        <div className="ws-card-inset p-2.5">
          <dt className="ws-muted">Failure Category</dt>
          <dd className="mt-0.5 ws-title">{job.failure_category || 'None'}</dd>
        </div>
      </dl>

      {job.error_summary && (
        <p className="ws-alert-error rounded-lg px-3 py-2 text-xs">
          {job.error_summary}
        </p>
      )}

      <div className="ws-card-inset p-3">
        <div className="flex items-center gap-1.5 text-xs font-medium" style={{ color: 'var(--ws-accent)' }}>
          <Terminal size={13} /> Execution Logs ({logs.length} chunks)
        </div>
        {logsError ? (
          <p className="mt-2 text-xs text-red-400">Logs unavailable: {logsError}</p>
        ) : logs.length === 0 ? (
          <p className="mt-2 text-xs ws-muted">No execution logs recorded for this job yet.</p>
        ) : (
          <pre className="ws-scrollbar mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap font-mono text-[11px] leading-5 ws-title">
            {logs.map((entry) => `[${entry.stream}] ${entry.content}`).join('\n')}
          </pre>
        )}
      </div>
    </section>
  )
}
