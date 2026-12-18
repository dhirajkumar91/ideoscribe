import { BarChart3, Plus } from 'lucide-react'
import { useState } from 'react'

export default function ExperimentMetricsPanel({
  run,
  metrics,
  onRecordMetric,
}) {
  const [name, setName] = useState('')
  const [value, setValue] = useState('')
  const [unit, setUnit] = useState('')
  const [datasetSplit, setDatasetSplit] = useState('validation')
  const [phase, setPhase] = useState('validation')
  const [sourceType, setSourceType] = useState('researcher_entered')
  const [error, setError] = useState('')

  async function handleSubmit(event) {
    event.preventDefault()
    if (!run) return
    setError('')
    try {
      await onRecordMetric(run.id, {
        metric_name: name.trim(),
        metric_value: Number(value),
        metric_unit: unit.trim(),
        dataset_split: datasetSplit,
        evaluation_phase: phase,
        source_type: sourceType,
        verification_status: sourceType === 'researcher_entered' ? 'reported' : 'parsed',
      })
      setName('')
      setValue('')
      setUnit('')
    } catch (err) {
      setError(err.message || 'Could not record metric.')
    }
  }

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex items-center gap-2">
        <BarChart3 size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Measured &amp; Recorded Metrics ({metrics.length})</h3>
      </div>

      {metrics.length === 0 ? (
        <p className="ws-card-inset border-dashed p-3 text-xs ws-muted">
          No measured metrics recorded for this run yet. Execution results and verified metrics appear here once recorded.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b ws-border-subtle ws-muted">
                <th className="py-2 pr-3 font-medium">Metric</th>
                <th className="py-2 pr-3 font-medium">Value</th>
                <th className="py-2 pr-3 font-medium">Split / Phase</th>
                <th className="py-2 pr-3 font-medium">Provenance</th>
                <th className="py-2 font-medium">Verification</th>
              </tr>
            </thead>
            <tbody>
              {metrics.map((m) => (
                <tr key={m.id} className="border-b ws-border-subtle ws-title">
                  <td className="py-2 pr-3 font-medium">{m.metric_name}</td>
                  <td className="py-2 pr-3 font-mono">{m.metric_value}{m.metric_unit ? ` ${m.metric_unit}` : ''}</td>
                  <td className="py-2 pr-3">{m.dataset_split} / {m.evaluation_phase}</td>
                  <td className="py-2 pr-3">{m.source_type}</td>
                  <td className="py-2">
                    <span className="ws-badge rounded px-1.5 py-0.5 text-[11px]">{m.verification_status}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {run && (
        <form onSubmit={handleSubmit} className="grid gap-2 border-t ws-border-subtle pt-3 text-xs sm:grid-cols-6">
          {error && <p className="ws-alert-error sm:col-span-6 rounded px-2.5 py-1.5">{error}</p>}
          <input required placeholder="Metric name (e.g., val_loss)" value={name} onChange={(e) => setName(e.target.value)} className="ws-input w-full" />
          <input required type="number" step="any" placeholder="Value" value={value} onChange={(e) => setValue(e.target.value)} className="ws-input w-full" />
          <input placeholder="Unit (opt)" value={unit} onChange={(e) => setUnit(e.target.value)} className="ws-input w-full" />
          <select value={datasetSplit} onChange={(e) => setDatasetSplit(e.target.value)} className="ws-select w-full">
            <option value="train">train</option>
            <option value="validation">validation</option>
            <option value="test">test (locked eval)</option>
          </select>
          <select value={sourceType} onChange={(e) => { setSourceType(e.target.value); setPhase(datasetSplit === 'test' ? 'evaluation' : 'validation') }} className="ws-select w-full">
            <option value="researcher_entered">researcher_entered</option>
            <option value="execution_generated">execution_generated</option>
          </select>
          <button type="submit" className="ws-btn-primary inline-flex items-center justify-center gap-1 px-3 text-xs">
            <Plus size={13} /> Record
          </button>
        </form>
      )}
    </section>
  )
}
