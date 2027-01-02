import { Download } from 'lucide-react'
import { useState } from 'react'

export default function ManuscriptExportDialog({
  manuscript,
  exportsList = [],
  supportedFormats = { markdown: true, latex: true, pdf: true, docx: false },
  onExport,
  onDownloadExport,
  busy = false,
}) {
  const [format, setFormat] = useState('markdown')
  const [venue, setVenue] = useState('')
  const [downloadingId, setDownloadingId] = useState('')
  const [downloadError, setDownloadError] = useState('')
  const canExport = manuscript?.status === 'approved' || manuscript?.status === 'exported'

  const handleDownload = async (ex) => {
    if (!onDownloadExport || !ex?.id) return
    setDownloadError('')
    setDownloadingId(ex.id)
    try {
      await onDownloadExport(ex)
    } catch (err) {
      setDownloadError(err.message || 'Could not download exported manuscript.')
    } finally {
      setDownloadingId('')
    }
  }

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">Download your paper</h4>
          <p className="text-[11px] ws-muted">
            Exports strictly from immutable researcher-approved versions; never auto-submits to venues.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={format} onChange={(e) => setFormat(e.target.value)} className="ws-select w-auto py-1 text-xs">
            <option value="markdown">Markdown (.md)</option>
            <option value="latex">LaTeX (.tex)</option>
            <option value="pdf">PDF (.pdf) {supportedFormats.pdf ? '' : '(Unavailable)'}</option>
            <option value="docx">DOCX (.docx) {supportedFormats.docx ? '' : '(Unsupported without python-docx)'}</option>
          </select>
          <input
            value={venue}
            onChange={(e) => setVenue(e.target.value)}
            placeholder="Target venue override"
            className="ws-input w-44 py-1 text-xs"
          />
          <button
            type="button"
            disabled={busy || !canExport}
            onClick={() => onExport({ export_format: format, target_venue: venue })}
            className="ws-btn-primary px-3 py-1.5 text-xs"
          >
            Export Approved Version
          </button>
        </div>
      </div>

      {!canExport && (
        <div className="ws-alert-warning">
          Manuscript must be approved before exporting an immutable publication artifact.
        </div>
      )}

      {downloadError && (
        <div className="ws-alert-error rounded px-2.5 py-1.5">
          {downloadError}
        </div>
      )}

      {exportsList.length > 0 && (
        <div className="space-y-1.5">
          {exportsList.map((ex) => {
            const canDownload = ex.export_status === 'completed' && Boolean(onDownloadExport)
            return (
              <div key={ex.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-2.5">
                <span className="font-mono ws-title">{ex.filename || ex.export_format} ({ex.export_status})</span>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] ws-muted">
                    {ex.size_bytes} bytes | SHA256: {ex.checksum?.slice(0, 12) || 'n/a'}
                  </span>
                  {canDownload && (
                    <button
                      type="button"
                      disabled={busy || downloadingId === ex.id}
                      onClick={() => handleDownload(ex)}
                      className="ws-btn-secondary inline-flex !min-h-7 items-center gap-1 px-2.5 text-[11px]"
                    >
                      <Download size={12} />
                      {downloadingId === ex.id ? 'Downloading...' : 'Download'}
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
