import { Package } from 'lucide-react'

export default function ExperimentArtifactsPanel({ artifacts }) {
  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex items-center gap-2">
        <Package size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Immutable Run Artifacts ({artifacts.length})</h3>
      </div>

      {artifacts.length === 0 ? (
        <p className="ws-card-inset border-dashed p-3 text-xs ws-muted">
          No artifacts registered for this run yet. Checkpoints, metrics files, and plots collected from sandboxed runs appear here with SHA-256 checksums.
        </p>
      ) : (
        <div className="space-y-2">
          {artifacts.map((art) => (
            <div key={art.id} className="ws-card-inset p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium ws-title">{art.relative_path}</span>
                <span className="ws-badge-accent rounded px-2 py-0.5 text-[11px]">{art.artifact_type}</span>
              </div>
              <p className="mt-1 font-mono text-[11px] ws-muted">
                sha256: {art.sha256} · {art.size_bytes} bytes · {art.storage_uri}
              </p>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
