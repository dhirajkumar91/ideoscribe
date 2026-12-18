import { CheckCircle2 } from 'lucide-react'

export default function EvaluationRunSelector({
  experiments,
  selectedExperimentId,
  onSelectExperiment,
  runs,
  selectedRunId,
  onSelectRun,
}) {
  const succeededRuns = runs.filter((r) => r.status === 'succeeded')

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide ws-muted">
        <CheckCircle2 size={14} style={{ color: 'var(--ws-success)' }} /> Completed Run Selector
      </div>
      <div className="grid gap-4 text-xs sm:grid-cols-2">
        <div>
          <label className="ws-label" htmlFor="eval-exp-select">Experiment</label>
          <select
            id="eval-exp-select"
            value={selectedExperimentId || ''}
            onChange={(e) => onSelectExperiment(e.target.value)}
            className="ws-select w-full"
          >
            <option value="">Select experiment…</option>
            {experiments.map((exp) => (
              <option key={exp.id} value={exp.id}>{exp.name} ({exp.framework})</option>
            ))}
          </select>
        </div>

        <div>
          <label className="ws-label" htmlFor="eval-run-select">Succeeded Execution Run</label>
          <select
            id="eval-run-select"
            value={selectedRunId || ''}
            onChange={(e) => onSelectRun(e.target.value)}
            className="ws-select w-full"
          >
            <option value="">Select completed run…</option>
            {succeededRuns.map((run) => (
              <option key={run.id} value={run.id}>
                RUN-{String(run.run_number).padStart(3, '0')} · split:{run.dataset_split_id.slice(0, 8)}
              </option>
            ))}
          </select>
        </div>
      </div>
      {selectedExperimentId && succeededRuns.length === 0 && (
        <p className="text-xs ws-muted">
          No succeeded runs available on this experiment yet. Incomplete or failed runs cannot be evaluated as succeeded.
        </p>
      )}
    </section>
  )
}
