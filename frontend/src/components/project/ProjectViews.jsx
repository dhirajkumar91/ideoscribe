import { useMemo, useState } from 'react'
import {
  ArrowLeft, BookOpen, CheckCircle2, FileText, Lightbulb, LoaderCircle,
  MessageSquare, PlayCircle, Plus, Search, Sparkles, Trash2, Upload,
} from 'lucide-react'
import GapActions from '../journey/GapActions'
import { gapStatusLabel, needsConfirmationRecovery } from '../../utils/researchJourney'

/*
 * The project's own pages, shown in the centre of the project workspace:
 * Papers, Gaps (list + details side by side) and Summaries. They used to be
 * squeezed into a narrow right-hand panel next to the chat.
 */

const PROJECT_VIEWS = [
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'papers', label: 'Papers', icon: FileText },
  { id: 'gaps', label: 'Gaps', icon: Lightbulb },
  { id: 'summaries', label: 'Summaries', icon: BookOpen },
]

function titleFor(value) {
  return String(value || '').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function gapTitle(gap, index = 0) {
  return gap?.gap_title || gap?.title || `Research gap ${index + 1}`
}

function statusStyle(status) {
  if (status === 'verified') {
    return { color: 'var(--ws-success)', borderColor: 'color-mix(in srgb, var(--ws-success) 38%, transparent)', backgroundColor: 'color-mix(in srgb, var(--ws-success) 12%, transparent)' }
  }
  if (status === 'investigating') {
    return { color: 'var(--ws-accent)', borderColor: 'var(--ws-accent-border)', backgroundColor: 'var(--ws-accent-soft)' }
  }
  if (status === 'discarded') {
    return { color: 'var(--ws-text-muted)', borderColor: 'var(--ws-border)', backgroundColor: 'var(--ws-panel)' }
  }
  return { color: '#60a5fa', borderColor: 'color-mix(in srgb, #3b82f6 38%, transparent)', backgroundColor: 'color-mix(in srgb, #3b82f6 12%, transparent)' }
}

function paperState(paper) {
  if (paper.analysis) return { label: 'Summarised', color: 'var(--ws-success)' }
  if (paper.analysisStatus === 'failed') return { label: 'Summary failed', color: 'var(--ws-error)' }
  if (paper.uploadStatus === 'failed') return { label: 'Upload failed', color: 'var(--ws-error)' }
  if (paper.uploadStatus === 'uploading') return { label: `Uploading ${paper.uploadProgress || 0}%`, color: 'var(--ws-text-muted)' }
  if (paper.serverPaperId) return { label: 'Ready', color: 'var(--ws-text-secondary)' }
  return { label: 'Queued', color: 'var(--ws-text-muted)' }
}

function ReportContent({ value }) {
  if (value == null) return <p className="text-sm ws-muted">No analysis details yet.</p>
  if (typeof value !== 'object') return <p className="whitespace-pre-wrap text-sm leading-7 ws-title">{String(value)}</p>
  if (Array.isArray(value)) return <div className="space-y-2">{value.map((item, index) => <article key={index} className="ws-card-inset p-3"><ReportContent value={item} /></article>)}</div>
  return <div className="space-y-5">{Object.entries(value).map(([key, child]) => {
    if (child == null || child === '' || (Array.isArray(child) && !child.length)) return null
    return <section key={key}><h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ws-accent)' }}>{titleFor(key)}</h4><ReportContent value={child} /></section>
  })}</div>
}

function EmptyState({ icon: Icon, title, children, action }) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center p-8">
      <div className="max-w-sm text-center">
        <Icon size={26} className="mx-auto" style={{ color: 'var(--ws-accent)' }} />
        <h2 className="mt-3 text-base font-semibold ws-title">{title}</h2>
        <p className="mt-2 text-sm leading-6 ws-muted">{children}</p>
        {action}
      </div>
    </div>
  )
}

function ViewHeader({ title, subtitle, children }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 pb-4">
      <div className="min-w-0">
        <h2 className="text-lg font-semibold tracking-tight ws-title">{title}</h2>
        {subtitle && <p className="mt-0.5 text-sm ws-muted">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  )
}

/** The row of project views under the journey bar. */
export function ProjectViewTabs({ view, setView, paperCount = 0, gapCount = 0 }) {
  const counts = { papers: paperCount, gaps: gapCount }
  return (
    <nav aria-label="Project views" data-testid="project-view-tabs" className="ws-header flex shrink-0 gap-1 overflow-x-auto border-b ws-border-subtle px-4">
      {PROJECT_VIEWS.map(({ id, label, icon: Icon }) => {
        const active = view === id
        return (
          <button
            key={id}
            type="button"
            onClick={() => setView(id)}
            aria-current={active ? 'page' : undefined}
            className="relative inline-flex h-10 shrink-0 items-center gap-1.5 px-3 text-sm font-medium transition hover:text-[var(--ws-text)]"
            style={{ color: active ? 'var(--ws-text)' : 'var(--ws-text-secondary)' }}
          >
            <Icon size={15} style={active ? { color: 'var(--ws-accent)' } : undefined} />
            {label}
            {counts[id] > 0 && <span className="ws-badge rounded-full px-1.5 py-0 text-[10px]">{counts[id]}</span>}
            {active && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full" style={{ backgroundColor: 'var(--ws-accent)' }} />}
          </button>
        )
      })}
    </nav>
  )
}

function PapersView({
  scope, papers, allProjectPapersCount, selectedPaperIds, togglePaperSelection, analyzingPaperIds,
  analyzePaper, uploadPaper, removePaper, onAddPapersClick, onSwitchToProjectScope, setSelectedPaperId,
  setView, runAction, loading, gapCount,
}) {
  const isSelectedScope = scope === 'selected'
  if (scope === 'general') {
    return (
      <EmptyState icon={FileText} title="No papers in a general chat">
        This chat isn’t using your papers. Set “Ask about” to “All my papers” to work with your PDFs.
      </EmptyState>
    )
  }
  return (
    <div className="mx-auto w-full max-w-5xl">
      <ViewHeader
        title={isSelectedScope ? 'Ticked papers' : 'Papers'}
        subtitle={isSelectedScope
          ? 'The chat answers only from these papers.'
          : 'Tick papers to ask the chat about just those. Summarise a paper to read its key points.'}
      >
        {papers.length > 0 && (
          <button type="button" disabled={loading} onClick={() => runAction('gaps')} className="ws-btn-secondary inline-flex items-center gap-1.5 px-3 text-sm disabled:opacity-50">
            <Lightbulb size={15} />{gapCount ? 'Find more gaps' : 'Find research gaps'}
          </button>
        )}
        {!isSelectedScope && (
          <button type="button" onClick={onAddPapersClick} className="ws-btn-primary inline-flex items-center gap-1.5 px-3 text-sm">
            <Plus size={15} />Add papers
          </button>
        )}
      </ViewHeader>

      <div data-testid="documents-list-container" className="ws-card overflow-hidden">
        {papers.length > 0 && (
          <div className="hidden grid-cols-[28px_minmax(0,1fr)_140px_220px] items-center gap-3 border-b ws-border-subtle px-4 py-2 text-[11px] font-medium uppercase tracking-wide ws-subtle-text md:grid">
            <span />
            <span>Paper</span>
            <span>Status</span>
            <span className="text-right">Actions</span>
          </div>
        )}
        {papers.map((paper) => {
          const state = paperState(paper)
          const busy = analyzingPaperIds.includes(paper.id)
          return (
            <div key={paper.id} className="grid grid-cols-[28px_minmax(0,1fr)] items-center gap-x-3 gap-y-2 border-b ws-border-subtle px-4 py-3 last:border-0 transition hover:bg-[var(--ws-input-hover)] md:grid-cols-[28px_minmax(0,1fr)_140px_220px]">
              <input
                type="checkbox"
                className="ws-checkbox"
                checked={selectedPaperIds.includes(paper.id)}
                onChange={() => togglePaperSelection(paper.id)}
                aria-label={`Select ${paper.file.name} for chat scope`}
              />
              <div className="min-w-0">
                <p className="flex items-center gap-2 text-sm font-medium ws-title" title={paper.file.name}>
                  <FileText size={15} className="shrink-0 ws-subtle-text" />
                  <span className="truncate">{paper.file.name}</span>
                </p>
                <p className="mt-0.5 pl-[23px] text-xs ws-subtle-text">
                  PDF · {(paper.file.size / 1024 / 1024).toFixed(1)} MB{paper.uploadedAt ? ` · added ${new Date(paper.uploadedAt).toLocaleDateString()}` : ''}
                </p>
                {paper.uploadError && <p className="mt-0.5 pl-[23px] text-xs" style={{ color: 'var(--ws-error)' }}>{paper.uploadError}</p>}
              </div>
              <span className="col-start-2 text-xs font-medium md:col-start-auto" style={{ color: state.color }}>
                {busy ? 'Summarising…' : state.label}
              </span>
              <div className="col-start-2 flex items-center gap-1.5 md:col-start-auto md:justify-end">
                {paper.analysis ? (
                  <button
                    type="button"
                    onClick={() => { setSelectedPaperId(paper.id); setView('summaries') }}
                    aria-label={`Open analysis for ${paper.file.name}`}
                    className="ws-btn-secondary inline-flex !min-h-8 items-center gap-1.5 px-2.5 text-xs"
                  >
                    <CheckCircle2 size={14} style={{ color: 'var(--ws-success)' }} />Read summary
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => analyzePaper(paper)}
                    disabled={!paper.serverPaperId || busy || paper.uploadStatus === 'uploading'}
                    aria-label={`Analyze ${paper.file.name}`}
                    className="ws-btn-secondary inline-flex !min-h-8 items-center gap-1.5 px-2.5 text-xs disabled:opacity-50"
                  >
                    {busy ? <LoaderCircle size={14} className="animate-spin" /> : <PlayCircle size={14} style={{ color: 'var(--ws-accent)' }} />}
                    Summarise
                  </button>
                )}
                {paper.uploadStatus === 'failed' && (
                  <button type="button" onClick={() => uploadPaper(paper)} className="ws-btn-ghost !min-h-8 px-2 text-xs" style={{ color: 'var(--ws-accent)' }}>
                    Retry
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => removePaper(paper)}
                  title="Remove from this project"
                  aria-label={`Remove ${paper.file.name}`}
                  className="ws-btn-ghost !min-h-8 px-2 ws-subtle-text hover:text-[var(--ws-error)]"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            </div>
          )
        })}
        {!papers.length && (
          isSelectedScope ? (
            <div className="px-6 py-12 text-center">
              <FileText size={22} className="mx-auto ws-subtle-text" />
              <p className="mt-3 text-sm font-medium ws-title">No papers ticked yet</p>
              <p className="mt-1 text-sm ws-muted">
                {allProjectPapersCount ? 'Set “Ask about” to “All my papers”, then tick the papers you want.' : 'Add PDFs to the project first.'}
              </p>
              {onSwitchToProjectScope && (
                <button type="button" onClick={onSwitchToProjectScope} className="ws-btn-secondary mt-4 px-3 py-1.5 text-sm">Choose papers</button>
              )}
            </div>
          ) : (
            <button type="button" onClick={onAddPapersClick} className="flex w-full flex-col items-center px-6 py-14 text-center transition hover:bg-[var(--ws-input-hover)]">
              <span className="ws-badge-accent flex h-12 w-12 items-center justify-center rounded-2xl"><Upload size={22} /></span>
              <span className="mt-4 text-base font-semibold ws-title">No papers yet</span>
              <span className="mt-1 max-w-sm text-sm ws-muted">Add the PDFs you are reading to begin. We’ll summarise them and help you find research gaps.</span>
              <span className="ws-btn-primary mt-4 inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"><Plus size={15} />Add papers</span>
            </button>
          )
        )}
      </div>
    </div>
  )
}

function GapCard({ gap, index, selected, active, onSelect, gapBusy, onGapAction, onInvestigateGap }) {
  const lifecycleStatus = gap.status || 'active'
  const verStatus = gap.verification_status || 'unverified'
  const suppCount = gap.supporting_evidence_count ?? (gap.evidence?.length || 0)
  const contraCount = gap.contradicting_evidence_count ?? 0
  return (
    <article
      className="ws-card-inset space-y-2 p-3 transition"
      style={selected ? { borderColor: 'var(--ws-accent)', backgroundColor: 'var(--ws-accent-soft)' } : active ? { borderColor: 'var(--ws-accent-border)' } : undefined}
    >
      <button type="button" onClick={onSelect} className="block w-full text-left" aria-pressed={selected}>
        <span className="flex items-start justify-between gap-2">
          <span className="line-clamp-2 text-sm font-semibold ws-title">{gapTitle(gap, index)}</span>
          <span className="ws-badge shrink-0 px-1.5 py-0.5 text-[10px] font-medium" style={statusStyle(lifecycleStatus)}>
            {gapStatusLabel(lifecycleStatus)}
          </span>
        </span>
        <span className="mt-1 line-clamp-2 block text-xs leading-5 ws-muted">
          {gap.gap_description || gap.description || gap.why_it_matters || ''}
        </span>
        <span className="mt-2 flex flex-wrap items-center gap-1 text-[10px]">
          {gap.primary_dimension && <span className="ws-badge-accent rounded px-1.5 py-0.5 font-medium">{titleFor(gap.primary_dimension)}</span>}
          {gap.id && (
            <span className="ws-badge px-1.5 py-0.5" title={`${suppCount} supporting / ${contraCount} contradicting sources`}>
              {verStatus === 'unverified' ? 'Not checked yet' : `Check: ${titleFor(verStatus)}`}
            </span>
          )}
          {gap.investigation_status === 'active' && (
            <span className="ws-badge px-1.5 py-0.5"><MessageSquare size={9} className="mr-0.5 inline" /> Has a chat</span>
          )}
        </span>
      </button>
      <div className="border-t ws-border-subtle pt-2">
        <GapActions gap={gap} size="xs" busy={gapBusy} onAction={onGapAction} onWork={onInvestigateGap} />
      </div>
      {needsConfirmationRecovery(gap) && (
        <div className="rounded border px-2.5 py-2 text-[11px] leading-4" style={{ borderColor: 'rgba(245, 158, 11, 0.45)', backgroundColor: 'rgba(245, 158, 11, 0.1)' }}>
          <p className="font-semibold" style={{ color: 'var(--ws-warning)' }}>Not fully confirmed yet</p>
          <p className="mt-0.5 ws-muted">
            {gap.development_eligibility_reason || 'This gap is marked confirmed, but its locked version is missing. Click “Finish confirming” before you start building on it.'}
          </p>
        </div>
      )}
    </article>
  )
}

function GapDetail({ detail, activeGapId, gapBusy, onGapAction, onInvestigateGap, report }) {
  return (
    <article className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-xl font-semibold tracking-tight ws-title">{gapTitle(detail)}</h3>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {detail.status && (
              <span className="ws-badge px-2 py-0.5 text-[11px] font-medium" style={statusStyle(detail.status)}>{gapStatusLabel(detail.status)}</span>
            )}
            {detail.primary_dimension && <span className="ws-badge-accent rounded-full px-2 py-0.5 text-[11px] font-medium">{titleFor(detail.primary_dimension)}</span>}
            {detail.gap_origin && <span className="ws-badge rounded-full px-2 py-0.5 text-[11px]">{titleFor(detail.gap_origin)}</span>}
            {detail.confidence && <span className="ws-badge rounded-full px-2 py-0.5 text-[11px]">{titleFor(detail.confidence)} confidence</span>}
          </div>
        </div>
      </div>

      {detail.id && (
        <div className="ws-card-inset p-3">
          <p className="mb-2 text-xs font-medium ws-muted">What to do next</p>
          <GapActions
            gap={detail}
            inChat={Boolean(activeGapId && detail.id === activeGapId)}
            busy={gapBusy}
            onAction={onGapAction}
            onWork={onInvestigateGap}
          />
        </div>
      )}

      {needsConfirmationRecovery(detail) && (
        <div className="rounded-lg border p-3 text-sm leading-6" style={{ borderColor: 'rgba(245, 158, 11, 0.45)', backgroundColor: 'rgba(245, 158, 11, 0.1)' }}>
          <p className="font-semibold" style={{ color: 'var(--ws-warning)' }}>Finish confirming this gap before you build on it</p>
          <p className="mt-1 ws-muted">
            {detail.development_eligibility_reason || 'Only confirmed gaps with a locked version can move on to planning and building. Review the evidence below and click “Finish confirming”.'}
          </p>
        </div>
      )}

      {(detail.gap_description || detail.description) && (
        <section>
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">The gap</h4>
          <p className="mt-1.5 text-sm leading-7 ws-title">{detail.gap_description || detail.description}</p>
        </section>
      )}

      {detail.why_it_matters && (
        <section>
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">Why it matters</h4>
          <p className="mt-1.5 text-sm leading-7 ws-title">{detail.why_it_matters}</p>
        </section>
      )}

      {(detail.originating_papers || detail.supporting_papers)?.length > 0 && (
        <section>
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">Found in</h4>
          <ul className="mt-1.5 space-y-1 text-sm ws-title">
            {(detail.originating_papers || detail.supporting_papers).map((paper, index) => (
              <li key={index} className="flex items-center gap-2"><FileText size={14} className="shrink-0 ws-subtle-text" /><span className="truncate">{paper}</span></li>
            ))}
          </ul>
        </section>
      )}

      {detail.evidence?.length > 0 && (
        <section>
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">Evidence from the papers</h4>
          {detail.evidence.map((evidence, index) => (
            <blockquote key={index} className="mt-2 border-l-2 pl-3 text-sm leading-6 ws-muted" style={{ borderColor: 'var(--ws-accent)' }}>
              <p>{evidence.observation}</p>
              <footer className="mt-1 text-xs ws-subtle-text">{evidence.paper}{evidence.page_or_section ? ` · ${evidence.page_or_section}` : ''}</footer>
            </blockquote>
          ))}
        </section>
      )}

      {detail.verification_reports?.length > 0 && (
        <section className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">Checks ({detail.verification_reports.length})</h4>
          {detail.verification_reports.map((vr) => (
            <div key={vr.id} className="ws-card-inset space-y-2 p-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold ws-title">{titleFor(vr.verification_mode)} · {titleFor(vr.verification_status)}</span>
                <span className="ws-badge px-1.5 py-0.5 text-[10px]" title="Supporting / contradicting sources">+{vr.supporting_count} / -{vr.contradicting_count + (vr.potentially_solved_count || 0)}</span>
              </div>
              <p className="leading-5 ws-muted">{vr.summary}</p>
              {vr.recommended_revised_statement && (
                <p className="leading-5 ws-title"><span className="font-medium">Suggested revision:</span> {vr.recommended_revised_statement}</p>
              )}
              {(vr.evidence || []).length > 0 && (
                <details>
                  <summary className="cursor-pointer text-[11px] font-medium" style={{ color: 'var(--ws-accent)' }}>Sources ({vr.evidence.length})</summary>
                  <div className="mt-2 space-y-1.5">
                    {vr.evidence.map((ev) => (
                      <div key={ev.id} className="rounded border ws-border-subtle p-2 text-[11px]">
                        <div className="flex items-center justify-between gap-1 font-medium ws-title">
                          <span className="truncate">{ev.source_title}</span>
                          <span className="ws-badge px-1 py-0">{ev.classification}</span>
                        </div>
                        <p className="mt-0.5 ws-muted">{ev.explanation}</p>
                        <p className="mt-0.5 truncate ws-subtle-text">{ev.source_identifier_or_url}</p>
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          ))}
        </section>
      )}

      {(detail.versions?.length > 0 || detail.decisions?.length > 0) && (
        <details className="ws-card-inset p-3">
          <summary className="cursor-pointer text-xs font-medium ws-muted">History</summary>
          {detail.versions?.length > 0 && (
            <div className="mt-3 space-y-1">
              <h4 className="text-[11px] font-semibold uppercase tracking-wide ws-subtle-text">Versions ({detail.versions.length})</h4>
              {detail.versions.map((ver) => (
                <div key={ver.id} className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="truncate ws-title">v{ver.version_number} · {titleFor(ver.change_type)}</span>
                  <span className="ws-subtle-text">{ver.change_reason || 'Saved'}</span>
                </div>
              ))}
            </div>
          )}
          {detail.decisions?.length > 0 && (
            <div className="mt-3 space-y-1">
              <h4 className="text-[11px] font-semibold uppercase tracking-wide ws-subtle-text">Decisions ({detail.decisions.length})</h4>
              {detail.decisions.slice(0, 6).map((dec) => (
                <div key={dec.id} className="text-[11px]">
                  <span className="font-medium ws-title">{titleFor(dec.decision_type)}</span>
                  <span className="ws-muted"> ({dec.from_status} → {dec.to_status})</span>
                  {dec.reason && <p className="ws-subtle-text">{dec.reason}</p>}
                </div>
              ))}
            </div>
          )}
        </details>
      )}

      {report?.report?.proposed_research_opportunities?.length > 0 && (
        <section className="border-t ws-border-subtle pt-4">
          <h4 className="text-xs font-semibold uppercase tracking-wide ws-subtle-text">Research opportunities from the latest gap search</h4>
          {report.report.proposed_research_opportunities.map((opportunity, index) => (
            <article key={index} className="border-b ws-border-subtle py-3 last:border-0">
              <p className="text-sm font-medium ws-title">{opportunity.research_question}</p>
              <p className="mt-1 text-sm leading-6 ws-muted">{opportunity.proposed_approach}</p>
              {opportunity.expected_contribution && <p className="mt-1 text-xs ws-subtle-text">Expected contribution: {opportunity.expected_contribution}</p>}
            </article>
          ))}
          {report.report.overall_conclusion && <p className="mt-2 text-sm leading-6 ws-muted">{report.report.overall_conclusion}</p>}
        </section>
      )}
    </article>
  )
}

function GapsView({
  scope, papers, gaps, discardedGaps = [], activeGapId = null, gapDetail = null, gapBusy = false, gapAttributionMissing = false,
  selectedGapIndex, setSelectedGapIndex, report, loading, runAction, onInvestigateGap, onGapAction,
}) {
  const isSelectedScope = scope === 'selected'
  const [gapFilter, setGapFilter] = useState('all')
  const [gapSearch, setGapSearch] = useState('')
  const [gapSort, setGapSort] = useState('updated_at')
  // On small screens the list and the details take turns; on wide screens they sit side by side.
  const [showDetailOnMobile, setShowDetailOnMobile] = useState(false)

  const allNavigableGaps = useMemo(() => [...gaps, ...discardedGaps], [gaps, discardedGaps])

  const displayedGaps = useMemo(() => {
    const pool = gapFilter === 'discarded' ? discardedGaps : gaps
    const needle = gapSearch.trim().toLowerCase()
    const filtered = pool.filter((gap) => {
      const status = String(gap.status || 'active')
      if (gapFilter === 'discarded') {
        if (status !== 'discarded' && !gap.is_discarded) return false
      } else if (gapFilter === 'all') {
        if (status === 'discarded' || gap.is_discarded) return false
      } else if (status !== gapFilter || gap.is_discarded) {
        return false
      }
      if (!needle) return true
      const title = String(gap.title || gap.gap_title || '').toLowerCase()
      const desc = String(gap.description || gap.gap_description || gap.why_it_matters || '').toLowerCase()
      const papersText = (gap.originating_papers || gap.supporting_papers || []).join(' ').toLowerCase()
      return title.includes(needle) || desc.includes(needle) || papersText.includes(needle)
    })
    const sorted = [...filtered]
    if (gapSort === 'title') {
      sorted.sort((a, b) => String(a.title || a.gap_title || '').localeCompare(String(b.title || b.gap_title || '')))
    } else if (gapSort === 'confidence') {
      const rank = { high: 0, medium: 1, low: 2 }
      sorted.sort((a, b) => (rank[String(a.confidence || '').toLowerCase()] ?? 3) - (rank[String(b.confidence || '').toLowerCase()] ?? 3))
    } else if (gapSort === 'status') {
      sorted.sort((a, b) => String(a.status || 'active').localeCompare(String(b.status || 'active')))
    }
    return sorted
  }, [gaps, discardedGaps, gapFilter, gapSearch, gapSort])

  if (scope === 'general') {
    return (
      <EmptyState icon={BookOpen} title="Gaps come from your papers">
        Set “Ask about” to “All my papers” to see or find research gaps.
      </EmptyState>
    )
  }

  if (!allNavigableGaps.length) {
    return (
      <EmptyState
        icon={Lightbulb}
        title={gapAttributionMissing ? 'No gaps attributed to selected papers' : 'No research gaps yet'}
        action={(
          <button type="button" disabled={!papers.length || loading} onClick={() => runAction('gaps')} className="ws-btn-primary mt-4 inline-flex items-center gap-1.5 px-3 py-1.5 text-sm disabled:opacity-50">
            {loading ? <LoaderCircle size={15} className="animate-spin" /> : <Sparkles size={15} />}
            {loading ? 'Looking for gaps…' : 'Find research gaps'}
          </button>
        )}
      >
        {gapAttributionMissing
          ? 'Existing project gaps do not include reliable attribution for your selected papers, so unfiltered project gaps are hidden. Run gap analysis for the selected papers to view scoped results.'
          : papers.length
            ? 'We’ll read your papers and list the open problems they leave behind. Then you pick one to work on.'
            : 'Add papers first. Gaps are found in the papers you add.'}
      </EmptyState>
    )
  }

  const inspectedGap = allNavigableGaps[selectedGapIndex] || allNavigableGaps[0] || null
  const detail = (gapDetail && inspectedGap && gapDetail.id === inspectedGap.id) ? gapDetail : inspectedGap
  const confirmedCount = gaps.filter((gap) => gap.status === 'verified').length

  function selectGap(gap, fallbackIndex) {
    const globalIdx = allNavigableGaps.findIndex((g) => (g.id && g.id === gap.id) || (g.gap_id && g.gap_id === gap.gap_id))
    setSelectedGapIndex(globalIdx >= 0 ? globalIdx : fallbackIndex)
    setShowDetailOnMobile(true)
  }

  return (
    <div className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 flex-col">
      <ViewHeader
        title="Research gaps"
        subtitle={`${gaps.length} gap${gaps.length === 1 ? '' : 's'}${confirmedCount ? ` · ${confirmedCount} confirmed` : ''}${discardedGaps.length ? ` · ${discardedGaps.length} discarded` : ''}. Pick one, check it’s still open, confirm it, then start building.`}
      >
        {onGapAction && !isSelectedScope && (
          <button type="button" onClick={() => onGapAction('create_related', null)} title="Write down a gap you found yourself" className="ws-btn-secondary inline-flex items-center gap-1.5 px-3 text-sm">
            <Plus size={15} />Add your own
          </button>
        )}
        <button type="button" disabled={!papers.length || loading} onClick={() => runAction('gaps')} className="ws-btn-primary inline-flex items-center gap-1.5 px-3 text-sm disabled:opacity-50">
          {loading ? <LoaderCircle size={15} className="animate-spin" /> : <Sparkles size={15} />}Find more
        </button>
      </ViewHeader>

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]">
        <section
          data-testid="gap-dashboard-container"
          className={`${showDetailOnMobile ? 'hidden lg:flex' : 'flex'} ws-card min-h-0 flex-col overflow-hidden p-3`}
        >
          <div className="shrink-0 space-y-2">
            <div className="flex items-center gap-1.5">
              <div className="relative min-w-0 flex-1">
                <Search size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 ws-subtle-text" />
                <input value={gapSearch} onChange={(e) => setGapSearch(e.target.value)} placeholder="Search gaps…" aria-label="Search gaps" className="ws-input !min-h-8 !py-1 !pl-8 text-xs" />
              </div>
              <select aria-label="Sort gaps" value={gapSort} onChange={(e) => setGapSort(e.target.value)} className="ws-select !min-h-8 w-28 !py-1 text-xs">
                <option value="updated_at">Recent</option>
                <option value="confidence">Confidence</option>
                <option value="status">Status</option>
                <option value="title">Title</option>
              </select>
            </div>
            <div className="ws-scrollbar flex items-center gap-1 overflow-x-auto pb-1">
              {[
                ['all', 'All'],
                ['active', gapStatusLabel('active')],
                ['investigating', gapStatusLabel('investigating')],
                ['verified', gapStatusLabel('verified')],
                ['discarded', discardedGaps.length ? `Discarded (${discardedGaps.length})` : 'Discarded'],
              ].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setGapFilter(key)}
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${gapFilter === key ? 'ws-badge-accent' : 'ws-badge hover:border-[var(--ws-border)]'}`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          {displayedGaps.length ? (
            <div className="ws-scrollbar mt-2 min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain pr-0.5">
              {displayedGaps.map((gap, index) => (
                <GapCard
                  key={gap.id || gap.gap_id || index}
                  gap={gap}
                  index={index}
                  selected={Boolean(detail && ((gap.id && gap.id === detail.id) || (gap.gap_id && gap.gap_id === detail.gap_id)))}
                  active={Boolean(activeGapId && gap.id === activeGapId)}
                  onSelect={() => selectGap(gap, index)}
                  gapBusy={gapBusy}
                  onGapAction={onGapAction}
                  onInvestigateGap={onInvestigateGap}
                />
              ))}
            </div>
          ) : (
            <p className="mt-4 text-xs leading-5 ws-subtle-text">{gapFilter === 'discarded' ? 'No discarded gaps.' : 'No gaps match this filter.'}</p>
          )}
        </section>

        <section
          data-testid="gap-detail-pane"
          className={`${showDetailOnMobile ? 'block' : 'hidden lg:block'} ws-card ws-scrollbar min-h-0 overflow-y-auto overscroll-contain p-5`}
        >
          <button type="button" onClick={() => setShowDetailOnMobile(false)} className="ws-btn-ghost mb-3 inline-flex items-center gap-1 px-2 text-xs lg:hidden">
            <ArrowLeft size={14} />All gaps
          </button>
          {detail ? (
            <GapDetail detail={detail} activeGapId={activeGapId} gapBusy={gapBusy} onGapAction={onGapAction} onInvestigateGap={onInvestigateGap} report={report} />
          ) : (
            <p className="text-sm ws-muted">Pick a gap on the left to see its details.</p>
          )}
        </section>
      </div>
    </div>
  )
}

function SummariesView({ scope, papers, selectedPaperId, setSelectedPaperId, analyzingPaperIds, analyzePaper, report, reportKind, loading }) {
  const isSelectedScope = scope === 'selected'
  const hasComparison = Boolean(reportKind?.includes('Comparison') && report && !isSelectedScope)
  // A comparison report, when there is one, is shown first; a paper picked in the list replaces it.
  const [showComparison, setShowComparison] = useState(true)

  if (scope === 'general') {
    return (
      <EmptyState icon={Sparkles} title="No summaries in a general chat">
        Set “Ask about” to “All my papers” to see or create paper summaries.
      </EmptyState>
    )
  }
  if (!papers.length) {
    return (
      <EmptyState icon={BookOpen} title="No summaries yet">
        {isSelectedScope ? 'Select at least one paper in Project scope to read its analysis.' : 'Upload a paper to read its analysis.'}
      </EmptyState>
    )
  }

  const selectedPaper = papers.find((paper) => paper.id === selectedPaperId) || papers[0]
  const comparisonOpen = hasComparison && showComparison

  return (
    <div className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 flex-col">
      <ViewHeader title="Summaries" subtitle="The key points, methods and findings of each paper." />
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <nav aria-label="Papers" className="ws-card ws-scrollbar max-h-56 overflow-y-auto p-2 lg:max-h-none">
          {hasComparison && (
            <button
              type="button"
              onClick={() => setShowComparison(true)}
              className="mb-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm transition hover:bg-[var(--ws-input-hover)]"
              style={comparisonOpen ? { backgroundColor: 'var(--ws-accent-soft)', color: 'var(--ws-accent)' } : undefined}
            >
              <Sparkles size={15} className="shrink-0" /><span className="truncate font-medium">Paper comparison</span>
            </button>
          )}
          {papers.map((paper) => {
            const current = !comparisonOpen && paper.id === selectedPaper.id
            return (
              <button
                key={paper.id}
                type="button"
                onClick={() => { setSelectedPaperId(paper.id); setShowComparison(false) }}
                className="flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition hover:bg-[var(--ws-input-hover)]"
                style={current ? { backgroundColor: 'var(--ws-accent-soft)' } : undefined}
              >
                <FileText size={15} className="mt-0.5 shrink-0" style={{ color: current ? 'var(--ws-accent)' : 'var(--ws-text-muted)' }} />
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium ws-title" title={paper.file.name}>{paper.file.name}</span>
                  <span className="block text-[11px]" style={{ color: paper.analysis ? 'var(--ws-success)' : 'var(--ws-text-muted)' }}>
                    {paper.analysis ? 'Summarised' : paper.analysisStatus === 'failed' ? 'Summary failed' : 'Not summarised'}
                  </span>
                </span>
              </button>
            )
          })}
        </nav>

        <section className="ws-card ws-scrollbar min-h-0 overflow-y-auto overscroll-contain p-6">
          <div className="mx-auto max-w-3xl">
            {comparisonOpen ? (
              <>
                <h3 className="mb-4 text-lg font-semibold ws-title">Paper comparison</h3>
                <ReportContent value={report.report ?? report} />
              </>
            ) : selectedPaper.analysis ? (
              <>
                <h3 className="mb-4 text-lg font-semibold ws-title">{selectedPaper.file.name}</h3>
                <ReportContent value={selectedPaper.analysis} />
              </>
            ) : (
              <div className="py-10 text-center">
                <BookOpen size={24} className="mx-auto ws-subtle-text" />
                <p className="mt-3 text-base font-medium ws-title">
                  {selectedPaper.analysisStatus === 'failed' ? 'The summary failed' : 'This paper isn’t summarised yet'}
                </p>
                <p className="mt-1 text-sm ws-muted">It takes about a minute. You can keep working meanwhile.</p>
                <button
                  type="button"
                  disabled={loading || !selectedPaper.serverPaperId || analyzingPaperIds.includes(selectedPaper.id)}
                  onClick={() => analyzePaper(selectedPaper)}
                  className="ws-btn-primary mt-4 px-3 py-1.5 text-sm"
                >
                  {analyzingPaperIds.includes(selectedPaper.id) ? 'Summarising…' : 'Summarise this paper'}
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}

/** One of the project's pages (papers, gaps or summaries) in the centre of the workspace. */
export default function ProjectViews(props) {
  const { view, scope } = props
  return (
    <div data-testid="project-view" data-view={view} data-scope={scope} className="ws-scrollbar flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto px-4 py-5 sm:px-6">
      {view === 'papers' && <PapersView {...props} gapCount={props.gaps.length} />}
      {view === 'gaps' && <GapsView {...props} />}
      {view === 'summaries' && <SummariesView {...props} />}
    </div>
  )
}
