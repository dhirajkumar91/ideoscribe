import { GitCommitHorizontal } from 'lucide-react'
import { useState } from 'react'

export default function ExperimentVersionHistory({
  experimentId,
  versions,
  selectedConfigId,
  onSelectConfig,
  onDiffConfig,
}) {
  const [diffResult, setDiffResult] = useState(null)
  const [diffError, setDiffError] = useState('')

  async function handleInspectDiff(verId) {
    setDiffError('')
    try {
      const res = await onDiffConfig(experimentId, verId)
      setDiffResult(res)
    } catch (err) {
      setDiffError(err.message || 'Could not compute configuration diff.')
    }
  }

  return (
    <section className="ws-card p-4">
      <div className="flex items-center gap-2">
        <GitCommitHorizontal size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Immutable Configuration Versions ({versions.length})</h3>
      </div>

      {versions.length === 0 ? (
        <p className="mt-2 text-xs ws-muted">No configuration versions recorded.</p>
      ) : (
        <div className="mt-3 space-y-2">
          {versions.map((ver) => {
            const selected = ver.id === selectedConfigId
            const cfg = ver.configuration_json || {}
            return (
              <div
                key={ver.id}
                className="ws-card-inset p-3 text-xs"
                style={selected ? { borderColor: 'var(--ws-accent-border)', backgroundColor: 'var(--ws-accent-soft)' } : undefined}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold ws-title">v{ver.version_number}</span>
                    <span className="ws-badge-accent rounded px-1.5 py-0.5 font-mono text-[11px]">{ver.config_sha256.slice(0, 12)}</span>
                    <span className="ws-muted">{ver.change_summary}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => onSelectConfig(ver.id)}
                      className={selected ? 'ws-btn-primary !min-h-7 px-2.5 text-[11px]' : 'ws-btn-secondary !min-h-7 px-2.5 text-[11px]'}
                    >
                      {selected ? 'Selected' : 'Select'}
                    </button>
                    {ver.parent_version_id && (
                      <button
                        type="button"
                        onClick={() => handleInspectDiff(ver.id)}
                        className="ws-btn-ghost !min-h-7 px-2.5 text-[11px]"
                      >
                        Diff Parent
                      </button>
                    )}
                  </div>
                </div>
                <p className="mt-1.5 text-[11px] ws-subtle-text">
                  lr={cfg.learning_rate} · bs={cfg.batch_size} · epochs={cfg.epoch_count} · seed={cfg.random_seed} · opt={cfg.optimizer}
                </p>
              </div>
            )
          })}
        </div>
      )}

      {diffError && <p className="ws-alert-error mt-2 rounded-lg px-3 py-1.5 text-xs">{diffError}</p>}
      {diffResult && (
        <div className="ws-card-inset mt-3 p-3 text-xs">
          <p className="font-semibold ws-title">
            Diff v{diffResult.base_version_number} → v{diffResult.target_version_number} ({diffResult.change_count} changes)
          </p>
          {diffResult.changes?.length ? (
            <ul className="mt-2 space-y-1 font-mono text-[11px]">
              {diffResult.changes.map((c) => (
                <li key={c.field} className="ws-muted">
                  <span style={{ color: 'var(--ws-accent)' }}>{c.field}</span>: {JSON.stringify(c.from)} → {JSON.stringify(c.to)}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 ws-subtle-text">No field differences detected.</p>
          )}
        </div>
      )}
    </section>
  )
}
