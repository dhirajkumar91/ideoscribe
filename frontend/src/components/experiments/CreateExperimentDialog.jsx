import { useState } from 'react'
import { X } from 'lucide-react'

const EMPTY_FORM = {
  name: '',
  description: '',
  research_objective: '',
  hypothesis_id: '',
  solution_design_id: '',
  methodology_id: '',
  model_design_id: '',
  architecture_version_id: '',
  code_project_id: '',
  code_generation_version_id: '',
  dataset_version_id: '',
  dataset_split_id: '',
  environment_id: '',
  framework: 'pytorch',
  entry_point: 'src/training/trainer.py',
  optimizer: 'adamw',
  learning_rate: '0.001',
  batch_size: '32',
  epoch_count: '10',
  random_seed: '42',
  selected_metrics: 'accuracy, loss',
  baseline_reference: '',
  researcher_notes: '',
  change_summary: 'Initial experiment configuration',
}

export default function CreateExperimentDialog({
  open,
  onClose,
  onCreate,
  sourceOptions,
}) {
  const [form, setForm] = useState(EMPTY_FORM)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (!open) return null

  const updateField = (key, value) => setForm((prev) => ({ ...prev, [key]: value }))

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    try {
      await onCreate({
        name: form.name.trim(),
        description: form.description.trim(),
        research_objective: form.research_objective.trim(),
        change_summary: form.change_summary.trim() || 'Initial experiment configuration',
        configuration: {
          hypothesis_id: form.hypothesis_id.trim(),
          solution_design_id: form.solution_design_id.trim(),
          methodology_id: form.methodology_id.trim(),
          model_design_id: form.model_design_id.trim(),
          architecture_version_id: form.architecture_version_id.trim(),
          code_project_id: form.code_project_id.trim(),
          code_generation_version_id: form.code_generation_version_id.trim(),
          dataset_version_id: form.dataset_version_id.trim(),
          dataset_split_id: form.dataset_split_id.trim(),
          environment_id: form.environment_id.trim(),
          framework: form.framework,
          entry_point: form.entry_point.trim() || 'src/training/trainer.py',
          optimizer: form.optimizer.trim() || 'adamw',
          learning_rate: Number(form.learning_rate),
          batch_size: Number(form.batch_size),
          epoch_count: Number(form.epoch_count),
          random_seed: Number(form.random_seed),
          selected_metrics: form.selected_metrics.split(',').map((s) => s.trim()).filter(Boolean),
          baseline_reference: form.baseline_reference.trim(),
          researcher_notes: form.researcher_notes.trim(),
        },
      })
      setForm(EMPTY_FORM)
      onClose()
    } catch (err) {
      setError(err.message || 'Could not create experiment.')
    } finally {
      setSubmitting(false)
    }
  }

  const hypotheses = sourceOptions?.hypotheses || []
  const designs = sourceOptions?.modelDesigns || []
  const codeProjects = sourceOptions?.codeProjects || []
  const environments = sourceOptions?.environments || []

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[1px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-experiment-title"
        className="ws-modal ws-scrollbar flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden shadow-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b ws-border-subtle px-6 py-4">
          <div>
            <h2 id="create-experiment-title" className="text-base font-semibold ws-title">
              Create Controlled Experiment
            </h2>
            <p className="mt-0.5 text-xs ws-muted">
              Configure a reproducible experiment with explicit approved artifact references.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="ws-btn-ghost rounded-lg p-1.5"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="ws-scrollbar min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5 text-xs">
          {error && <p className="ws-alert-error rounded-lg px-3 py-2 text-xs">{error}</p>}

          <section className="space-y-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider ws-muted">
              Core Experiment Configuration
            </h3>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="ws-label" htmlFor="exp-name">
                  Experiment Name <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-name"
                  required
                  value={form.name}
                  onChange={(e) => updateField('name', e.target.value)}
                  placeholder="e.g., DSS Conformer Baseline v1"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-framework">
                  Framework <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <select
                  id="exp-framework"
                  value={form.framework}
                  onChange={(e) => updateField('framework', e.target.value)}
                  className="ws-select w-full"
                >
                  <option value="pytorch">PyTorch</option>
                  <option value="tensorflow">TensorFlow</option>
                  <option value="jax">JAX</option>
                </select>
              </div>
            </div>

            <div>
              <label className="ws-label" htmlFor="exp-objective">
                Research Objective <span style={{ color: 'var(--ws-error)' }}>*</span>
              </label>
              <textarea
                id="exp-objective"
                required
                rows={2}
                value={form.research_objective}
                onChange={(e) => updateField('research_objective', e.target.value)}
                placeholder="State the measurable question this controlled run tests…"
                className="ws-textarea w-full"
              />
            </div>
          </section>

          <section className="space-y-4 border-t ws-border-subtle pt-5">
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: 'var(--ws-accent)' }}>
                Explicit Approved Source References
              </h3>
              <p className="mt-0.5 text-[11px] ws-subtle-text">
                Select or enter exact immutable artifact UUIDs (no automatic substitution).
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="ws-label" htmlFor="exp-hyp-id">
                  Hypothesis ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-hyp-id"
                  required
                  list="exp-hypotheses"
                  value={form.hypothesis_id}
                  onChange={(e) => updateField('hypothesis_id', e.target.value)}
                  placeholder="Approved hypothesis UUID"
                  className="ws-input w-full"
                />
                <datalist id="exp-hypotheses">
                  {hypotheses.map((h) => <option key={h.id} value={h.id}>{h.title} ({h.status})</option>)}
                </datalist>
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-sol-id">
                  Solution Design ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-sol-id"
                  required
                  value={form.solution_design_id}
                  onChange={(e) => updateField('solution_design_id', e.target.value)}
                  placeholder="Approved solution design UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-meth-id">
                  Methodology ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-meth-id"
                  required
                  value={form.methodology_id}
                  onChange={(e) => updateField('methodology_id', e.target.value)}
                  placeholder="Methodology UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-model-id">
                  Model Design ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-model-id"
                  required
                  list="exp-designs"
                  value={form.model_design_id}
                  onChange={(e) => updateField('model_design_id', e.target.value)}
                  placeholder="Approved model design UUID"
                  className="ws-input w-full"
                />
                <datalist id="exp-designs">
                  {designs.map((d) => <option key={d.id} value={d.id}>{d.model_name} ({d.review_status})</option>)}
                </datalist>
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-arch-id">
                  Architecture Version ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-arch-id"
                  required
                  value={form.architecture_version_id}
                  onChange={(e) => updateField('architecture_version_id', e.target.value)}
                  placeholder="Locked architecture version UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-cp-id">
                  Code Project ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-cp-id"
                  required
                  list="exp-code-projects"
                  value={form.code_project_id}
                  onChange={(e) => updateField('code_project_id', e.target.value)}
                  placeholder="Approved code project UUID"
                  className="ws-input w-full"
                />
                <datalist id="exp-code-projects">
                  {codeProjects.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.review_status})</option>)}
                </datalist>
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-cv-id">
                  Code Generation Version ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-cv-id"
                  required
                  value={form.code_generation_version_id}
                  onChange={(e) => updateField('code_generation_version_id', e.target.value)}
                  placeholder="Approved code version UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-dv-id">
                  Dataset Version ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-dv-id"
                  required
                  value={form.dataset_version_id}
                  onChange={(e) => updateField('dataset_version_id', e.target.value)}
                  placeholder="Immutable dataset version UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-split-id">
                  Dataset Split ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-split-id"
                  required
                  value={form.dataset_split_id}
                  onChange={(e) => updateField('dataset_split_id', e.target.value)}
                  placeholder="Approved split UUID"
                  className="ws-input w-full"
                />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-env-id">
                  Environment ID <span style={{ color: 'var(--ws-error)' }}>*</span>
                </label>
                <input
                  id="exp-env-id"
                  required
                  list="exp-envs"
                  value={form.environment_id}
                  onChange={(e) => updateField('environment_id', e.target.value)}
                  placeholder="Validated environment UUID"
                  className="ws-input w-full"
                />
                <datalist id="exp-envs">
                  {environments.map((ev) => <option key={ev.id} value={ev.id}>{ev.environment_name} ({ev.framework})</option>)}
                </datalist>
              </div>
            </div>
          </section>

          <section className="space-y-4 border-t ws-border-subtle pt-5">
            <h3 className="text-xs font-semibold uppercase tracking-wider ws-muted">
              Training Hyperparameters
            </h3>
            <div className="grid gap-4 sm:grid-cols-4">
              <div>
                <label className="ws-label" htmlFor="exp-opt">Optimizer</label>
                <input id="exp-opt" value={form.optimizer} onChange={(e) => updateField('optimizer', e.target.value)} className="ws-input w-full" />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-lr">Learning Rate</label>
                <input id="exp-lr" type="number" step="any" value={form.learning_rate} onChange={(e) => updateField('learning_rate', e.target.value)} className="ws-input w-full" />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-bs">Batch Size</label>
                <input id="exp-bs" type="number" value={form.batch_size} onChange={(e) => updateField('batch_size', e.target.value)} className="ws-input w-full" />
              </div>
              <div>
                <label className="ws-label" htmlFor="exp-seed">Seed</label>
                <input id="exp-seed" type="number" value={form.random_seed} onChange={(e) => updateField('random_seed', e.target.value)} className="ws-input w-full" />
              </div>
            </div>
          </section>

          <div className="flex items-center justify-end gap-2 border-t ws-border-subtle pt-4">
            <button type="button" onClick={onClose} className="ws-btn-secondary px-4 text-xs font-medium">
              Cancel
            </button>
            <button type="submit" disabled={submitting} className="ws-btn-primary px-4 text-xs">
              {submitting ? 'Creating…' : 'Create Experiment'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
