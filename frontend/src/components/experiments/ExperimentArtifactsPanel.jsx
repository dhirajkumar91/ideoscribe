import { Download, Package } from 'lucide-react'
import { downloadExecutionArtifact, downloadRunArtifact } from '../../services/experimentService'

export default function ExperimentArtifactsPanel({ artifacts = [], runId = null, executionId = null, onDownload = null }) {
  const canDownload = Boolean(onDownload || runId || executionId)

  async function handleDownload(art) {
    if (onDownload) {
      await onDownload(art)
      return
    }
    const res = runId
      ? await downloadRunArtifact(runId, art.id, art.relative_path)
      : await downloadExecutionArtifact(executionId, art.id, art.relative_path)
    const url = window.URL.createObjectURL(res.blob)
    try {
      const a = document.createElement('a')
      a.href = url
      a.download = res.filename || art.relative_path
      document.body.appendChild(a)
      a.click()
      a.remove()
    } finally {
      window.URL.revokeObjectURL(url)
    }
  }

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex items-center gap-2">
        <Package size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Files saved by this run ({artifacts.length})</h3>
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
                <div className="flex items-center gap-2">
                  <span className="ws-badge-accent rounded px-2 py-0.5 text-[11px]">{art.artifact_type}</span>
                  {canDownload && art.id && (
                    <button
                      type="button"
                      onClick={() => {
                        void handleDownload(art)
                      }}
                      className="ws-btn-secondary !min-h-6 px-2 text-[11px]"
                    >
                      <Download size={12} /> Download
                    </button>
                  )}
                </div>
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
