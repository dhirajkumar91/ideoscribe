import { Link } from 'react-router-dom'
import { FileText, Lock } from 'lucide-react'
import { isDevelopmentEligible } from '../../utils/researchJourney'

// How to start a paper on the Write paper page: pick one of the project's confirmed (locked)
// research gaps. The paper is then written from that gap and the project's papers.
export default function WritePaperStart({ projectId, gaps = [], paperCount = 0, loading = false, onWrite }) {
  const ready = gaps.filter(isDevelopmentEligible)
  const open = gaps.filter((gap) => !gap.is_discarded && gap.status !== 'discarded' && !isDevelopmentEligible(gap))
  const workspace = `/projects/${encodeURIComponent(projectId)}`

  return (
    <section className="ws-card space-y-3 p-4 text-xs" aria-labelledby="write-paper-start">
      <div>
        <h3 id="write-paper-start" className="flex items-center gap-2 text-sm font-semibold ws-title">
          <FileText size={15} /> Write a paper from a research gap
        </h3>
        <p className="mt-1 leading-relaxed ws-muted">
          The paper is a research proposal built on one confirmed gap. It reads
          {paperCount ? ` the ${paperCount} paper${paperCount === 1 ? '' : 's'} in this project first, ` : ' the papers in this project first, '}
          then related library papers, and cites every fact. It never invents results.
        </p>
      </div>

      {loading ? (
        <p className="ws-muted">Loading this project’s gaps…</p>
      ) : ready.length ? (
        <ul className="space-y-2">
          {ready.map((gap) => (
            <li key={gap.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium ws-title" title={gap.title}>{gap.title}</span>
                {gap.research_question && <span className="mt-0.5 block truncate text-[11px] ws-muted">{gap.research_question}</span>}
              </span>
              <button type="button" onClick={() => onWrite(gap)} className="ws-btn-primary px-3 py-1.5 text-xs">
                <FileText size={13} /> Write paper
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <div className="ws-card-inset space-y-2 p-3">
          <p className="flex items-start gap-2 ws-title">
            <Lock size={13} className="mt-0.5 shrink-0" />
            {open.length
              ? `None of this project’s ${open.length} gap${open.length === 1 ? ' is' : 's are'} confirmed yet. Confirm one to write a paper from it.`
              : paperCount
                ? 'This project has no research gaps yet. Find gaps in its papers, then confirm one.'
                : 'Add papers to this project first (for example, pick them in the research chat), find a gap in them, then confirm it.'}
          </p>
          <Link to={workspace} className="ws-btn-secondary inline-flex px-3 py-1.5 text-xs">
            Go to step 1: Papers &amp; gaps
          </Link>
        </div>
      )}
    </section>
  )
}
