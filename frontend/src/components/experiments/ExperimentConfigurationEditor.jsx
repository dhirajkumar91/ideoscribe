import { useState } from 'react'
import { Save } from 'lucide-react'

export default function ExperimentConfigurationEditor({
  experiment,
  activeConfigVersion,
  onSaveNewVersion,
}) {
  const baseCfg = activeConfigVersion?.configuration_json || {}
  const [optimizer, setOptimizer] = useState(baseCfg.optimizer || 'adamw')
  const [learningRate, setLearningRate] = useState(String(baseCfg.learning_rate ?? 0.001))
  const [batchSize, setBatchSize] = useState(String(baseCfg.batch_size ?? 32))
  const [epochCount, setEpochCount] = useState(String(baseCfg.epoch_count ?? 10))
  const [seed, setSeed] = useState(String(baseCfg.random_seed ?? 42))
  const [hyperparamsJson, setHyperparamsJson] = useState(JSON.stringify(baseCfg.hyperparameters || {}, null, 2))
  const [notes, setNotes] = useState(baseCfg.researcher_notes || '')
  const [summary, setSummary] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  if (!activeConfigVersion) {
    return (
      <section className="ws-card p-4 text-xs ws-muted">
        No immutable configuration versions saved yet.
      </section>
    )
  }

  async function handleSave(event) {
    event.preventDefault()
    setError('')
    let parsedHyper
    try {
      parsedHyper = hyperparamsJson.trim() ? JSON.parse(hyperparamsJson) : {}
    } catch {
      setError('Hyperparameters must be valid JSON.')
      return
    }
    setSaving(true)
    try {
      await onSaveNewVersion(experiment.id, {
        parent_version_id: activeConfigVersion.id,
        change_summary: summary.trim() || `Updated training params from v${activeConfigVersion.version_number}`,
        configuration: {
          ...baseCfg,
          optimizer: optimizer.trim() || 'adamw',
          learning_rate: Number(learningRate),
          batch_size: Number(batchSize),
          epoch_count: Number(epochCount),
          random_seed: Number(seed),
          hyperparameters: parsedHyper,
          researcher_notes: notes,
        },
      })
      setSummary('')
    } catch (err) {
      setError(err.message || 'Could not save new configuration version.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="ws-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold ws-title">
          Configuration Editor (Creating from v{activeConfigVersion.version_number})
        </h3>
        <span className="font-mono text-[11px] ws-subtle-text">
          SHA-256: {activeConfigVersion.config_sha256.slice(0, 12)}…
        </span>
      </div>
      <p className="mt-1 text-xs ws-muted">
        Previous configuration versions are immutable. Saving creates a new append-only configuration version.
      </p>

      <form onSubmit={handleSave} className="mt-4 space-y-4 text-xs">
        {error && <p className="ws-alert-error rounded-lg px-3 py-2">{error}</p>}

        <div className="grid gap-3 sm:grid-cols-5">
          <div>
            <label className="ws-label" htmlFor="cfg-opt">Optimizer</label>
            <input id="cfg-opt" value={optimizer} onChange={(e) => setOptimizer(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cfg-lr">Learning Rate</label>
            <input id="cfg-lr" type="number" step="any" value={learningRate} onChange={(e) => setLearningRate(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cfg-bs">Batch Size</label>
            <input id="cfg-bs" type="number" value={batchSize} onChange={(e) => setBatchSize(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cfg-ep">Epochs</label>
            <input id="cfg-ep" type="number" value={epochCount} onChange={(e) => setEpochCount(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cfg-seed">Random Seed</label>
            <input id="cfg-seed" type="number" value={seed} onChange={(e) => setSeed(e.target.value)} className="ws-input w-full" />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="ws-label" htmlFor="cfg-json">Hyperparameters (JSON)</label>
            <textarea id="cfg-json" rows={4} value={hyperparamsJson} onChange={(e) => setHyperparamsJson(e.target.value)} className="ws-textarea w-full font-mono text-[11px]" />
          </div>
          <div className="space-y-3">
            <div>
              <label className="ws-label" htmlFor="cfg-summary">
                Change Summary <span style={{ color: 'var(--ws-error)' }}>*</span>
              </label>
              <input id="cfg-summary" required placeholder="e.g., Halved learning rate to improve stability" value={summary} onChange={(e) => setSummary(e.target.value)} className="ws-input w-full" />
            </div>
            <div>
              <label className="ws-label" htmlFor="cfg-notes">Researcher Notes</label>
              <input id="cfg-notes" value={notes} onChange={(e) => setNotes(e.target.value)} className="ws-input w-full" />
            </div>
          </div>
        </div>

        <div className="flex justify-end">
          <button type="submit" disabled={saving} className="ws-btn-primary inline-flex items-center gap-1.5 px-3.5 text-xs">
            <Save size={13} /> {saving ? 'Saving Version…' : 'Save New Immutable Version'}
          </button>
        </div>
      </form>
    </section>
  )
}
