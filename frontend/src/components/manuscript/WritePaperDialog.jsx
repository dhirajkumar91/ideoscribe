import { useState } from 'react'
import { FileText, LoaderCircle } from 'lucide-react'
import { createPaperFromGap } from '../../services/manuscriptService'

const LENGTHS = [
  ['short', 'Short', '~3,500 words · 10 sources'],
  ['full', 'Full', '~6,000 words · 16 sources'],
  ['long', 'Long', '~9,000 words · 22 sources'],
]

// Starts a research proposal paper for a verified research gap. The paper is then written
// step by step on the project's Write paper page. paperCount: the project's uploaded papers
// (null when unknown); they are read and cited first.
export default function WritePaperDialog({ gap, open, onClose, onCreated, paperCount = null }) {
  const [length, setLength] = useState('full')
  const [citationStyle, setCitationStyle] = useState('IEEE')
  const [targetVenue, setTargetVenue] = useState('')
  const [researchArea, setResearchArea] = useState('general')
  const [authorNote, setAuthorNote] = useState('')
  const [authors, setAuthors] = useState('')
  const [affiliation, setAffiliation] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  if (!open || !gap) return null

  async function handleSubmit(e) {
    e.preventDefault()
    setSubmitting(true)
    setError('')
    try {
      const manuscript = await createPaperFromGap(gap.id, {
        length,
        citation_style: citationStyle,
        target_venue: targetVenue.trim(),
        research_area: researchArea.trim() || 'general',
        author_note: authorNote.trim(),
        authors: authors.trim(),
        affiliation: affiliation.trim(),
      })
      onCreated?.(manuscript)
    } catch (err) {
      setError(err.message || 'Could not start the paper.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-[2px]">
      <form onSubmit={handleSubmit} className="ws-modal flex max-h-[92vh] w-full max-w-lg flex-col overflow-hidden shadow-2xl">
        <div className="flex items-center justify-between border-b ws-border-subtle px-6 py-4">
          <div className="min-w-0">
            <h3 className="flex items-center gap-2 text-base font-semibold ws-title">
              <FileText size={16} /> Write a research paper
            </h3>
            <p className="mt-0.5 truncate text-xs ws-muted">From gap: {gap.title}</p>
          </div>
          <button type="button" onClick={onClose} className="ws-btn-ghost px-2 py-1 text-xs">Close</button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6 text-xs">
          {error && <div className="ws-alert-error">{error}</div>}

          <div className="ws-card-inset p-3 leading-relaxed ws-muted">
            Writes an original <span className="ws-title">research proposal</span>: introduction, related work,
            the gap, research questions, proposed approach, evaluation plan, expected outcomes, limitations,
            ethics and references, with figures (architecture, gap map, work plan), tables (prior work,
            hypotheses, evaluation design, threats) and numbered equations. Facts come only from library
            papers and are cited; no results are invented, because the proposed study has not been run yet.
          </div>

          <p className="leading-relaxed ws-muted">
            <span className="font-medium ws-title">Sources:</span>{' '}
            {paperCount
              ? `the ${paperCount} paper${paperCount === 1 ? '' : 's'} in this project come first (those picked in the research chat are all used), then related library papers fill the rest.`
              : 'related papers found in the library. Papers you add to this project (for example, picked in the research chat) are always used first.'}
          </p>

          <div className="space-y-1.5">
            <span className="ws-label">Length</span>
            <div className="grid grid-cols-3 gap-2">
              {LENGTHS.map(([value, label, hint]) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => setLength(value)}
                  className={`rounded-lg border p-2 text-left ${length === value ? 'ws-card ws-title' : 'ws-card-inset ws-muted'}`}
                  style={length === value ? { borderColor: 'var(--ws-accent)' } : undefined}
                >
                  <div className="font-medium">{label}</div>
                  <div className="text-[10px] ws-muted">{hint}</div>
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="ws-label">Citation style</span>
              <select value={citationStyle} onChange={(e) => setCitationStyle(e.target.value)} className="ws-select">
                <option value="IEEE">IEEE</option>
                <option value="ACM">ACM</option>
                <option value="APA 7">APA 7</option>
                <option value="Chicago">Chicago</option>
                <option value="Vancouver">Vancouver</option>
              </select>
            </label>
            <label className="space-y-1.5">
              <span className="ws-label">Target venue (optional)</span>
              <input value={targetVenue} onChange={(e) => setTargetVenue(e.target.value)} className="ws-input" placeholder="e.g., IEEE Access" />
            </label>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="ws-label">Authors (optional)</span>
              <input value={authors} maxLength={600} onChange={(e) => setAuthors(e.target.value)} className="ws-input" placeholder="e.g., A. Sharma, R. Gupta" />
            </label>
            <label className="space-y-1.5">
              <span className="ws-label">Affiliation (optional)</span>
              <input value={affiliation} maxLength={400} onChange={(e) => setAffiliation(e.target.value)} className="ws-input" placeholder="e.g., Dept. of CSE, ABC University" />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="ws-label">Research area</span>
            <input value={researchArea} onChange={(e) => setResearchArea(e.target.value)} className="ws-input" />
          </label>

          <label className="block space-y-1.5">
            <span className="ws-label">Guidance for the writer (optional)</span>
            <textarea
              rows={3}
              maxLength={1500}
              value={authorNote}
              onChange={(e) => setAuthorNote(e.target.value)}
              className="ws-textarea"
              placeholder="e.g., Aim at clinicians as well as ML researchers; emphasise low-resource settings."
            />
          </label>
        </div>

        <div className="flex shrink-0 justify-end gap-2 border-t ws-border-subtle px-6 py-4" style={{ backgroundColor: 'var(--ws-panel)' }}>
          <button type="button" onClick={onClose} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
          <button type="submit" disabled={submitting} className="ws-btn-primary px-4 py-1.5 text-xs">
            {submitting ? <LoaderCircle size={13} className="animate-spin" /> : <FileText size={13} />}
            {submitting ? 'Starting…' : 'Start writing'}
          </button>
        </div>
      </form>
    </div>
  )
}
