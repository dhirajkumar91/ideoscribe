import { useEffect, useState } from 'react'
import { ImageIcon, Table2 } from 'lucide-react'
import { fetchPaperFigureUrl } from '../../services/manuscriptService'

const CITE = /(?:\[[A-Za-z0-9_.:-]+\])+/g

// Table cells keep citation keys ("[smith2021deep]"); show them as the reference numbers the
// exports will print, when known.
function withNumbers(text, numbers) {
  return String(text ?? '').replace(CITE, (run) => {
    const nums = [...run.matchAll(/\[([A-Za-z0-9_.:-]+)\]/g)]
      .map((m) => numbers[m[1]])
      .filter(Boolean)
    return nums.length ? nums.map((n) => `[${n}]`).join(', ') : run
  })
}

function FigurePreview({ manuscriptId, visual, refreshKey }) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    let revoked = false
    let objectUrl = ''
    fetchPaperFigureUrl(manuscriptId, visual.key)
      .then((u) => {
        objectUrl = u
        if (revoked) URL.revokeObjectURL(u)
        else setUrl(u)
      })
      .catch((err) => setError(err.message || 'Could not load the figure.'))
    return () => {
      revoked = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [manuscriptId, visual.key, refreshKey])

  if (error) return <div className="ws-alert-error text-xs">{error}</div>
  if (!url) return <div className="h-40 animate-pulse rounded-lg ws-card-inset" />
  // The figure is drawn on white, as it will be printed.
  return (
    <div className="rounded-lg bg-white p-2">
      <img src={url} alt={visual.caption} className="mx-auto max-h-[420px] w-auto max-w-full" />
    </div>
  )
}

function TablePreview({ visual, numbers }) {
  return (
    <div className="overflow-x-auto rounded-lg ws-card-inset">
      <table className="w-full text-left text-[11px]">
        <thead>
          <tr className="border-b ws-border-subtle">
            {visual.columns.map((c) => (
              <th key={c} className="px-2.5 py-1.5 font-semibold ws-title">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {visual.rows.map((row, i) => (
            <tr key={i} className="border-b ws-border-subtle last:border-b-0 align-top">
              {row.map((cell, j) => (
                <td key={j} className="px-2.5 py-1.5 ws-muted">{withNumbers(cell, numbers)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// Figures and tables planned for a paper written from a research gap. They are placed in the text
// by markers such as {{figure:pipeline}}; the PDF and DOCX exports typeset them there.
export default function PaperVisualsPanel({ manuscriptId, visuals = [], citations = [], sections = [], refreshKey }) {
  if (!visuals.length) return null
  const numbers = {}
  for (const c of citations) {
    if (c.citation_key && c.reference_number) numbers[c.citation_key] = c.reference_number
  }
  const sectionHeading = Object.fromEntries(sections.map((s) => [s.section_type, s.heading]))
  const placed = new Set()
  for (const s of sections) {
    for (const m of (s.content || '').matchAll(/\{\{\s*(figure|table)\s*:\s*([A-Za-z0-9_-]+)\s*\}\}/g)) {
      placed.add(m[2].toLowerCase())
    }
  }
  const ordered = [...visuals].sort((a, b) =>
    a.kind === b.kind ? a.number - b.number : a.kind === 'figure' ? -1 : 1,
  )

  return (
    <section className="ws-card space-y-4 p-4">
      <div>
        <h3 className="text-sm font-semibold ws-title">Figures and tables of this paper</h3>
        <p className="mt-1 text-xs leading-relaxed ws-muted">
          Each item is placed in the text where its marker stands, for example{' '}
          <code className="rounded px-1 ws-card-inset">{'{{figure:pipeline}}'}</code>. Move a marker in the editor to move
          the item; delete it to leave the item out. The PDF and Word exports draw them in place with numbered captions.
        </p>
      </div>
      {ordered.map((visual) => {
        const label = `${visual.kind === 'figure' ? 'Fig.' : 'Table'} ${visual.number}`
        return (
          <article key={visual.key} className="space-y-2">
            <header className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
              {visual.kind === 'figure' ? <ImageIcon size={13} className="ws-muted" /> : <Table2 size={13} className="ws-muted" />}
              <span className="font-semibold ws-title">{label}.</span>
              <span className="ws-title">{withNumbers(visual.caption, numbers)}</span>
              <span className="ws-muted">· {sectionHeading[visual.section_type] || visual.section_type}</span>
              {!placed.has(visual.key) && <span className="ws-badge">not placed in the text</span>}
            </header>
            {visual.kind === 'figure' ? (
              <FigurePreview manuscriptId={manuscriptId} visual={visual} refreshKey={refreshKey} />
            ) : (
              <TablePreview visual={visual} numbers={numbers} />
            )}
          </article>
        )
      })}
    </section>
  )
}
