import { GitBranch } from 'lucide-react'
import { useState } from 'react'

const RELATIONSHIPS = [
  'baseline',
  'derived',
  'ablation',
  'replication',
  'follow_up',
  'parameter_variation',
  'architecture_variation',
  'dataset_variation',
]

export default function ExperimentLineageGraph({
  experimentId,
  experiments,
  lineage,
  onAddLineage,
}) {
  const [parentId, setParentId] = useState('')
  const [relationship, setRelationship] = useState('ablation')
  const [rationale, setRationale] = useState('')
  const [error, setError] = useState('')

  const candidates = experiments.filter((e) => e.id !== experimentId)
  const nameOf = (id) => experiments.find((e) => e.id === id)?.name || id.slice(0, 8)

  async function handleAdd(event) {
    event.preventDefault()
    if (!parentId) return
    setError('')
    try {
      await onAddLineage(experimentId, {
        parent_experiment_id: parentId,
        relationship_type: relationship,
        rationale: rationale.trim(),
      })
      setParentId('')
      setRationale('')
    } catch (err) {
      setError(err.message || 'Could not link lineage parent.')
    }
  }

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex items-center gap-2">
        <GitBranch size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Experiment Lineage (Acyclic Parent–Child DAG)</h3>
      </div>

      <div className="grid gap-3 text-xs sm:grid-cols-2">
        <div className="ws-card-inset p-3">
          <p className="font-semibold ws-title">Parent Experiments ({lineage?.parents?.length || 0})</p>
          {lineage?.parents?.length ? (
            <ul className="mt-2 space-y-1.5">
              {lineage.parents.map((edge) => (
                <li key={edge.id} className="ws-title">
                  <span className="font-medium" style={{ color: 'var(--ws-accent)' }}>{nameOf(edge.parent_experiment_id)}</span>
                  {' · '}
                  <span className="ws-muted">{edge.relationship_type}</span>
                  {edge.rationale ? ` — ${edge.rationale}` : ''}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1.5 ws-muted">No parent experiments linked.</p>
          )}
        </div>

        <div className="ws-card-inset p-3">
          <p className="font-semibold ws-title">Derived Children ({lineage?.children?.length || 0})</p>
          {lineage?.children?.length ? (
            <ul className="mt-2 space-y-1.5">
              {lineage.children.map((edge) => (
                <li key={edge.id} className="ws-title">
                  <span className="font-medium" style={{ color: 'var(--ws-accent)' }}>{nameOf(edge.child_experiment_id)}</span>
                  {' · '}
                  <span className="ws-muted">{edge.relationship_type}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1.5 ws-muted">No child experiments yet.</p>
          )}
        </div>
      </div>

      {candidates.length > 0 && (
        <form onSubmit={handleAdd} className="grid gap-2 border-t ws-border-subtle pt-3 text-xs sm:grid-cols-4">
          {error && <p className="ws-alert-error sm:col-span-4 rounded px-2.5 py-1.5">{error}</p>}
          <select required value={parentId} onChange={(e) => setParentId(e.target.value)} className="ws-select w-full">
            <option value="">Select parent experiment…</option>
            {candidates.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <select value={relationship} onChange={(e) => setRelationship(e.target.value)} className="ws-select w-full">
            {RELATIONSHIPS.map((rel) => <option key={rel} value={rel}>{rel}</option>)}
          </select>
          <input placeholder="Scientific rationale" value={rationale} onChange={(e) => setRationale(e.target.value)} className="ws-input w-full" />
          <button type="submit" className="ws-btn-secondary px-3 text-xs font-medium">
            Link Parent
          </button>
        </form>
      )}
    </section>
  )
}
