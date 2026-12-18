import { Check, SlidersHorizontal, X } from 'lucide-react'
import { useState } from 'react'
import OptimizationTrialTable from './OptimizationTrialTable'

export default function OptimizationStudyDashboard({
  experimentId,
  study,
  onCreateStudy,
  onApproveStudy,
  onCancelStudy,
}) {
  const [name, setName] = useState('')
  const [strategy, setStrategy] = useState('bayesian_optimization')
  const [objective, setObjective] = useState('macro_f1')
  const [direction, setDirection] = useState('maximize')
  const [lrLow, setLrLow] = useState('0.0001')
  const [lrHigh, setLrHigh] = useState('0.01')
  const [budget, setBudget] = useState('4')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  async function handleCreate(event) {
    event.preventDefault()
    if (!experimentId) return
    setError('')
    setSubmitting(true)
    try {
      await onCreateStudy(experimentId, {
        name: name.trim(),
        strategy,
        objective_metric: objective.trim(),
        direction,
        evaluation_split: 'validation',
        trial_budget: Number(budget),
        search_space: [
          {
            name: 'learning_rate',
            param_type: 'float',
            low: Number(lrLow),
            high: Number(lrHigh),
            log_scale: true,
          },
        ],
      })
      setName('')
    } catch (err) {
      setError(err.message || 'Could not plan optimization study.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="ws-card p-5 space-y-4 text-xs">
      <div className="flex items-center gap-2">
        <SlidersHorizontal size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Controlled Hyperparameter Optimization (Validation Split Only)</h3>
      </div>

      <form onSubmit={handleCreate} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6 items-end">
        {error && <p className="sm:col-span-2 lg:col-span-6 ws-alert-error">{error}</p>}
        <label className="space-y-1">
          <span className="ws-label">Study name</span>
          <input required placeholder="Study name" value={name} onChange={(e) => setName(e.target.value)} className="ws-input text-xs" />
        </label>
        <label className="space-y-1">
          <span className="ws-label">Search strategy</span>
          <select value={strategy} onChange={(e) => setStrategy(e.target.value)} className="ws-select text-xs">
            <option value="bayesian_optimization">Bayesian Optimization</option>
            <option value="random_search">Random Search</option>
            <option value="grid_search">Grid Search</option>
            <option value="successive_halving">Successive Halving</option>
            <option value="hyperband">Hyperband</option>
          </select>
        </label>
        <label className="space-y-1">
          <span className="ws-label">Validation metric</span>
          <input required placeholder="Val metric" value={objective} onChange={(e) => setObjective(e.target.value)} className="ws-input text-xs" />
        </label>
        <label className="space-y-1">
          <span className="ws-label">Direction</span>
          <select value={direction} onChange={(e) => setDirection(e.target.value)} className="ws-select text-xs">
            <option value="maximize">Maximize</option>
            <option value="minimize">Minimize</option>
          </select>
        </label>
        <div className="space-y-1">
          <span className="ws-label">LR range (min / max)</span>
          <div className="flex gap-1.5">
            <input type="number" step="any" title="LR Low" value={lrLow} onChange={(e) => setLrLow(e.target.value)} className="ws-input w-1/2 text-xs" />
            <input type="number" step="any" title="LR High" value={lrHigh} onChange={(e) => setLrHigh(e.target.value)} className="ws-input w-1/2 text-xs" />
          </div>
        </div>
        <div className="space-y-1">
          <span className="ws-label">Budget & action</span>
          <div className="flex gap-1.5">
            <input type="number" min="1" max="50" title="Trial Budget" value={budget} onChange={(e) => setBudget(e.target.value)} className="ws-input w-16 text-xs" />
            <button type="submit" disabled={!experimentId || submitting} className="ws-btn-primary flex-1 h-[36px] text-xs">
              Plan Study
            </button>
          </div>
        </div>
      </form>

      {study && (
        <div className="ws-card-inset p-3.5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="font-semibold ws-title">{study.name}</span>
              <span className="ml-2 ws-muted">({study.strategy} · {study.status})</span>
            </div>
            <div className="flex items-center gap-2">
              {study.status === 'awaiting_approval' && (
                <button
                  type="button"
                  onClick={() => onApproveStudy(study.id, { approved_for_execution: true, max_trials_to_submit: 2 })}
                  className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                  style={{ color: 'var(--ws-success)', borderColor: 'color-mix(in srgb, var(--ws-success) 40%, transparent)' }}
                >
                  <Check size={12} /> Approve & Queue Trials
                </button>
              )}
              {study.status !== 'cancelled' && study.status !== 'completed' && (
                <button
                  type="button"
                  onClick={() => onCancelStudy(study.id)}
                  className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                  style={{ color: 'var(--ws-error)', borderColor: 'color-mix(in srgb, var(--ws-error) 35%, transparent)' }}
                >
                  <X size={12} /> Cancel Study
                </button>
              )}
            </div>
          </div>
          <OptimizationTrialTable trials={study.trials} />
        </div>
      )}
    </section>
  )
}
