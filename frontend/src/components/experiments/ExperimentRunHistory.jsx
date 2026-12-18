import { PlayCircle, RotateCcw, StopCircle } from 'lucide-react'
import { useState } from 'react'
import { statusBadgeClass } from './experimentUiUtils'

export default function ExperimentRunHistory({
  experiment,
  selectedConfigVersion,
  runs,
  selectedRunId,
  onSelectRun,
  onSubmitRun,
  onCancelRun,
  onRetryRun,
}) {
  const [approved, setApproved] = useState(false)
  const [gpuConfirmed, setGpuConfirmed] = useState(false)
  const [notes, setNotes] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const needsGpuConfirm = Boolean(selectedConfigVersion?.configuration_json?.resource_requirements?.gpu_requested)

  async function handleSubmitRun(event) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await onSubmitRun(experiment.id, {
        config_version_id: selectedConfigVersion?.id || null,
        approved_for_execution: approved,
        gpu_confirmed: gpuConfirmed,
        notes: notes.trim(),
      })
      setApproved(false)
      setNotes('')
    } catch (err) {
      setError(err.message || 'Could not queue experiment run.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="ws-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold ws-title">Experiment Runs / Execution Attempts ({runs.length})</h3>
        {selectedConfigVersion && (
          <span className="text-[11px] ws-subtle-text">
            Target config: v{selectedConfigVersion.version_number}
          </span>
        )}
      </div>

      <form onSubmit={handleSubmitRun} className="ws-card-inset mt-3 space-y-3 p-3 text-xs">
        {error && <p className="ws-alert-error rounded px-2.5 py-1.5">{error}</p>}
        <label className="flex items-center gap-2 ws-title">
          <input
            type="checkbox"
            className="ws-checkbox"
            checked={approved}
            onChange={(e) => setApproved(e.target.checked)}
          />
          <span>I have reviewed the immutable configuration and approve queuing this sandboxed execution run.</span>
        </label>
        {needsGpuConfirm && (
          <label className="ws-alert-warning flex items-center gap-2 rounded-lg px-2.5 py-1.5">
            <input
              type="checkbox"
              className="ws-checkbox"
              checked={gpuConfirmed}
              onChange={(e) => setGpuConfirmed(e.target.checked)}
            />
            <span>Explicitly confirm GPU container allocation (will fail closed if GPU container runtime is unavailable).</span>
          </label>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Run notes (optional)"
            className="ws-input min-w-48 flex-1"
          />
          <button
            type="submit"
            disabled={!approved || submitting || experiment.status === 'archived'}
            className="ws-btn-primary inline-flex items-center gap-1.5 px-3.5 text-xs"
          >
            <PlayCircle size={14} /> {submitting ? 'Queueing…' : 'Submit Approved Run'}
          </button>
        </div>
      </form>

      {runs.length === 0 ? (
        <p className="mt-3 text-xs ws-muted">No execution attempts yet. Approve and submit a run above.</p>
      ) : (
        <div className="mt-3 space-y-2">
          {runs.map((run) => {
            const selected = run.id === selectedRunId
            const canCancel = ['queued', 'preparing', 'running'].includes(run.status)
            const canRetry = ['failed', 'timed_out', 'cancelled', 'worker_interrupted'].includes(run.status)
            return (
              <div
                key={run.id}
                className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                style={selected ? { borderColor: 'var(--ws-accent-border)', backgroundColor: 'var(--ws-accent-soft)' } : undefined}
              >
                <button type="button" onClick={() => onSelectRun(run.id)} className="min-w-0 flex-1 text-left">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold ws-title">RUN-{String(run.run_number).padStart(3, '0')}</span>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusBadgeClass(run.status)}`}>
                      {run.status}
                    </span>
                    <span className="font-mono text-[11px] ws-subtle-text">job:{run.execution_job_id.slice(0, 8)}</span>
                    {run.retried_from_run_id && (
                      <span className="text-[11px]" style={{ color: 'var(--ws-warning)' }}>retry</span>
                    )}
                  </div>
                  {run.notes && <p className="mt-1 text-[11px] ws-muted">{run.notes}</p>}
                </button>
                <div className="flex items-center gap-1.5">
                  {canCancel && (
                    <button
                      type="button"
                      onClick={() => onCancelRun(run.id)}
                      className="ws-alert-error inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium"
                    >
                      <StopCircle size={12} /> Cancel
                    </button>
                  )}
                  {canRetry && (
                    <button
                      type="button"
                      onClick={() => onRetryRun(run.id, experiment.id)}
                      className="ws-btn-secondary inline-flex !min-h-7 items-center gap-1 px-2 text-[11px]"
                    >
                      <RotateCcw size={12} /> Retry New Run
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
