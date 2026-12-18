import { useState } from 'react'

export default function CreateManuscriptDialog({ open, onClose, onCreate }) {
  const [title, setTitle] = useState('')
  const [researchArea, setResearchArea] = useState('general')
  const [manuscriptType, setManuscriptType] = useState('research_article')
  const [targetVenue, setTargetVenue] = useState('')
  const [citationStyle, setCitationStyle] = useState('IEEE')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  if (!open) return null

  async function handleSubmit(e) {
    e.preventDefault()
    if (!title.trim()) {
      setError('Manuscript title is required.')
      return
    }
    setSubmitting(true)
    setError('')
    try {
      await onCreate({
        title: title.trim(),
        research_area: researchArea.trim() || 'general',
        manuscript_type: manuscriptType,
        target_venue: targetVenue.trim(),
        citation_style: citationStyle,
      })
      setTitle('')
      onClose()
    } catch (err) {
      setError(err.message || 'Failed to create manuscript.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[2px]">
      <form onSubmit={handleSubmit} className="ws-modal w-full max-w-lg overflow-hidden shadow-2xl">
        <div className="flex items-center justify-between border-b ws-border-subtle px-6 py-4">
          <div>
            <h3 className="text-base font-semibold ws-title">Create Research Manuscript</h3>
            <p className="mt-0.5 text-xs ws-muted">Configure target venue, document format, and citation style.</p>
          </div>
          <button type="button" onClick={onClose} className="ws-btn-ghost px-2 py-1 text-xs">Close</button>
        </div>

        <div className="p-6 space-y-4">
          {error && <div className="ws-alert-error">{error}</div>}
          <label className="block space-y-1.5 text-xs">
            <span className="ws-label">Title</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} className="ws-input" placeholder="e.g., Deep Scattering Spectrum Features for Dysarthric Speech" />
          </label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
            <label className="space-y-1.5">
              <span className="ws-label">Manuscript Type</span>
              <select value={manuscriptType} onChange={(e) => setManuscriptType(e.target.value)} className="ws-select">
                <option value="research_article">Research Article</option>
                <option value="conference_paper">Conference Paper</option>
                <option value="review_article">Review Article</option>
                <option value="short_paper">Short Paper</option>
                <option value="technical_report">Technical Report</option>
                <option value="thesis_chapter">Thesis Chapter</option>
              </select>
            </label>
            <label className="space-y-1.5">
              <span className="ws-label">Citation Style</span>
              <select value={citationStyle} onChange={(e) => setCitationStyle(e.target.value)} className="ws-select">
                <option value="IEEE">IEEE</option>
                <option value="APA 7">APA 7</option>
                <option value="ACM">ACM</option>
                <option value="Chicago">Chicago</option>
                <option value="Vancouver">Vancouver</option>
              </select>
            </label>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 text-xs">
            <label className="space-y-1.5">
              <span className="ws-label">Research Area</span>
              <input value={researchArea} onChange={(e) => setResearchArea(e.target.value)} className="ws-input" />
            </label>
            <label className="space-y-1.5">
              <span className="ws-label">Target Venue</span>
              <input value={targetVenue} onChange={(e) => setTargetVenue(e.target.value)} className="ws-input" placeholder="e.g., IEEE TASLP" />
            </label>
          </div>
        </div>

        <div className="flex justify-end gap-2 border-t ws-border-subtle px-6 py-4" style={{ backgroundColor: 'var(--ws-panel)' }}>
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button type="submit" disabled={submitting} className="ws-btn-primary px-4 py-1.5 text-xs">
            {submitting ? 'Creating...' : 'Create Manuscript'}
          </button>
        </div>
      </form>
    </div>
  )
}
