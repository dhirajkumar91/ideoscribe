import { Archive, Pencil } from 'lucide-react'
import { useState } from 'react'
import { statusBadgeClass } from './experimentUiUtils'

export default function ExperimentDetails({
  experiment,
  onUpdate,
  onArchive,
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState('')
  const [objective, setObjective] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState('')

  function startEdit() {
    setName(experiment.name)
    setObjective(experiment.research_objective)
    setDescription(experiment.description || '')
    setEditing(true)
    setError('')
  }

  async function saveEdit(event) {
    event.preventDefault()
    try {
      await onUpdate(experiment.id, {
        name: name.trim(),
        research_objective: objective.trim(),
        description: description.trim(),
      })
      setEditing(false)
    } catch (err) {
      setError(err.message || 'Could not update experiment.')
    }
  }

  return (
    <section className="ws-card p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold ws-title sm:text-lg">{experiment.name}</h2>
            <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${statusBadgeClass(experiment.status)}`}>
              {experiment.status}
            </span>
            <span className="ws-badge-accent rounded-full px-2.5 py-0.5 text-[11px] font-medium">
              {experiment.framework}
            </span>
          </div>
          <p className="mt-1 text-sm ws-muted">{experiment.research_objective}</p>
          {experiment.description && <p className="mt-1 text-xs ws-subtle-text">{experiment.description}</p>}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={startEdit}
            className="ws-btn-secondary inline-flex !min-h-8 items-center gap-1.5 px-2.5 text-xs font-medium"
          >
            <Pencil size={13} /> Edit Metadata
          </button>
          {experiment.status !== 'archived' && (
            <button
              type="button"
              onClick={() => onArchive(experiment.id)}
              className="ws-alert-warning inline-flex min-h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium"
            >
              <Archive size={13} /> Archive
            </button>
          )}
        </div>
      </div>

      {editing && (
        <form onSubmit={saveEdit} className="mt-4 space-y-3 border-t ws-border-subtle pt-4 text-xs">
          {error && <p className="ws-alert-error rounded-lg px-3 py-2">{error}</p>}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="ws-label" htmlFor="edit-exp-name">Name</label>
              <input id="edit-exp-name" value={name} onChange={(e) => setName(e.target.value)} className="ws-input w-full" />
            </div>
            <div>
              <label className="ws-label" htmlFor="edit-exp-obj">Objective</label>
              <input id="edit-exp-obj" value={objective} onChange={(e) => setObjective(e.target.value)} className="ws-input w-full" />
            </div>
          </div>
          <div>
            <label className="ws-label" htmlFor="edit-exp-desc">Description</label>
            <textarea id="edit-exp-desc" rows={2} value={description} onChange={(e) => setDescription(e.target.value)} className="ws-textarea w-full" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setEditing(false)} className="ws-btn-secondary px-3 text-xs font-medium">Cancel</button>
            <button type="submit" className="ws-btn-primary px-3 text-xs">Save Metadata</button>
          </div>
        </form>
      )}
    </section>
  )
}
