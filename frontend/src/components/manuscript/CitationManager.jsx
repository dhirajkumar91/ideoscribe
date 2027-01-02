import { useState } from 'react'

export default function CitationManager({
  citations = [],
  validationReport,
  citationStyle = 'IEEE',
  onValidateCitations,
  onUpdateCitation,
  validating = false,
}) {
  const [editingId, setEditingId] = useState('')
  const [draft, setDraft] = useState({ title: '', authors: '', year: '', venue: '', doi: '', source_url: '' })

  const startEdit = (c) => {
    const meta = c.bibliographic_metadata || {}
    setEditingId(c.id)
    setDraft({
      title: meta.title || '',
      authors: Array.isArray(meta.authors) ? meta.authors.join(', ') : '',
      year: meta.year || '',
      venue: meta.venue || '',
      doi: c.doi || '',
      source_url: c.source_url || '',
    })
  }

  const handleSave = async (c) => {
    if (!onUpdateCitation) return
    await onUpdateCitation(c.id, {
      title: draft.title.trim(),
      authors: draft.authors.split(',').map((a) => a.trim()).filter(Boolean),
      year: draft.year.trim(),
      venue: draft.venue.trim(),
      doi: draft.doi.trim(),
      source_url: draft.source_url.trim(),
    })
    setEditingId('')
  }

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold ws-title">References ({citationStyle})</h4>
          <p className="text-[11px] ws-muted">
            Total: {citations.length} | Missing metadata is never invented automatically; enter verified details manually.
          </p>
        </div>
        <button
          type="button"
          disabled={validating}
          onClick={() => onValidateCitations()}
          className="ws-btn-secondary px-2.5 py-1 text-xs"
        >
          {validating ? 'Validating...' : 'Validate Citations & Numbering'}
        </button>
      </div>

      {validationReport?.unresolved_keys?.length > 0 && (
        <div className="ws-alert-error">
          Unresolved in-text keys: {validationReport.unresolved_keys.join(', ')}
        </div>
      )}
      {validationReport?.uncited_keys?.length > 0 && (
        <div className="ws-alert-warning">
          Uncited bibliography entries: {validationReport.uncited_keys.join(', ')}
        </div>
      )}
      {validationReport?.duplicates?.length > 0 && (
        <div className="ws-alert-warning">
          Duplicate references detected: {validationReport.duplicates.length}
        </div>
      )}

      {!citations.length ? (
        <div className="ws-muted">No project papers linked yet.</div>
      ) : (
        <div className="space-y-2">
          {citations.map((c) => {
            const isEditing = editingId === c.id
            const meta = c.bibliographic_metadata || {}
            return (
              <div key={c.id || c.citation_key} className="ws-card-inset p-2.5 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono" style={{ color: 'var(--ws-accent)' }}>[{c.citation_key}]</span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="ws-badge text-[10px]">{c.verification_status}</span>
                    {meta.title_source === 'paper_analysis' && (
                      <span className="ws-badge text-[10px]">title from analysis</span>
                    )}
                    {c.missing_fields?.length > 0 && (
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px] font-medium"
                        style={{ backgroundColor: 'color-mix(in srgb, var(--ws-warning) 16%, transparent)', color: 'var(--ws-warning)' }}
                      >
                        Missing: {c.missing_fields.join(', ')}
                      </span>
                    )}
                    {onUpdateCitation && c.id && !isEditing && (
                      <button
                        type="button"
                        disabled={validating}
                        onClick={() => startEdit(c)}
                        className="ws-btn-ghost !min-h-6 px-2 text-[10px]"
                      >
                        Edit metadata
                      </button>
                    )}
                  </div>
                </div>
                <p className="ws-title">{c.formatted_reference}</p>
                {c.missing_fields?.length > 0 && !isEditing && (
                  <p className="text-[10px] ws-subtle-text">
                    PDF uploads do not always include embedded bibliographic metadata. Enter verified {c.missing_fields.join(', ')} manually.
                  </p>
                )}
                {c.doi && !isEditing && <div className="text-[11px] ws-muted">DOI: {c.doi}</div>}

                {isEditing && (
                  <div className="grid gap-2 border-t pt-2 sm:grid-cols-2" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                    <label className="space-y-1 sm:col-span-2">
                      <span className="ws-label">Title</span>
                      <input
                        value={draft.title}
                        onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="Verified paper title"
                      />
                    </label>
                    <label className="space-y-1 sm:col-span-2">
                      <span className="ws-label">Authors (comma-separated)</span>
                      <input
                        value={draft.authors}
                        onChange={(e) => setDraft((d) => ({ ...d, authors: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="A. Smith, B. Patel"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Year</span>
                      <input
                        value={draft.year}
                        onChange={(e) => setDraft((d) => ({ ...d, year: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="2026"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Venue / Journal</span>
                      <input
                        value={draft.venue}
                        onChange={(e) => setDraft((d) => ({ ...d, venue: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="Interspeech / IEEE TASLP"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">DOI</span>
                      <input
                        value={draft.doi}
                        onChange={(e) => setDraft((d) => ({ ...d, doi: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="10.xxxx/xxxxx"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Source URL</span>
                      <input
                        value={draft.source_url}
                        onChange={(e) => setDraft((d) => ({ ...d, source_url: e.target.value }))}
                        className="ws-input text-xs"
                        placeholder="https://..."
                      />
                    </label>
                    <div className="flex justify-end gap-2 sm:col-span-2">
                      <button type="button" onClick={() => setEditingId('')} className="ws-btn-ghost !min-h-7 px-2.5 text-xs">
                        Cancel
                      </button>
                      <button type="button" disabled={validating} onClick={() => handleSave(c)} className="ws-btn-primary !min-h-7 px-3 text-xs">
                        Save Metadata
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
