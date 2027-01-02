import { useState } from 'react'

export default function ManuscriptExportDialog({
  manuscript,
  exportsList = [],
  supportedFormats = { markdown: true, latex: true, pdf: true, docx: false },
  onExport,
  onDownload,
  onDownloadDraft,
  busy = false,
}) {
  const [draftBusy, setDraftBusy] = useState('')
  const [format, setFormat] = useState(supportedFormats.docx ? 'docx' : 'markdown')
  const [venue, setVenue] = useState('')
  const canExport = manuscript?.status === 'approved' || manuscript?.status === 'exported'
  const stillWriting = manuscript?.generation_state?.status === 'running'

  async function draft(fmt) {
    setDraftBusy(fmt)
    try {
      await onDownloadDraft?.(fmt)
    } finally {
      setDraftBusy('')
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

      {onDownloadDraft && (
        <div className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-2.5">
          <span className="ws-muted">
            <span className="font-medium ws-title">Download draft</span> · the current text, marked “DRAFT · not
            approved”. No approval needed; nothing is recorded.
          </span>
          <span className="flex items-center gap-1.5">
            {[['pdf', 'PDF'], ['docx', 'DOCX'], ['markdown', 'Markdown']].map(([fmt, label]) => (
              <button
                key={fmt}
                type="button"
                disabled={Boolean(draftBusy) || stillWriting || (fmt === 'docx' && !supportedFormats.docx) || (fmt === 'pdf' && !supportedFormats.pdf)}
                onClick={() => draft(fmt)}
                className="ws-btn-secondary !min-h-6 px-2 py-0.5 text-[11px]"
                title={stillWriting ? 'Available once the paper has finished writing (or is paused)' : undefined}
              >
                {draftBusy === fmt ? 'Preparing…' : label}
              </button>
            ))}
          </span>
        </div>
      )}

      {!canExport && (
        <div className="ws-alert-warning">
          Approve the manuscript to export a final, versioned copy. You can download a draft above at any time.
        </div>
      )}

      {exportsList.length > 0 && (
        <div className="space-y-1.5">
          {exportsList.map((ex) => (
            <div key={ex.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-2.5">
              <span className="font-mono ws-title">{ex.filename || ex.export_format} ({ex.export_status})</span>
              <span className="flex items-center gap-2 text-[11px] ws-muted">
                {ex.size_bytes} bytes | SHA256: {ex.checksum?.slice(0, 12) || 'n/a'}
                {onDownload && ex.export_status === 'completed' && (
                  <button type="button" onClick={() => onDownload(ex)} className="ws-btn-secondary !min-h-6 px-2 py-0.5 text-[11px]">
                    Download
                  </button>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
