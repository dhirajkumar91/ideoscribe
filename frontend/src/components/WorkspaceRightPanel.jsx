import { useMemo, useState } from 'react'
import {
  BookOpen, Check, CheckCircle2, FileText, GitFork, LoaderCircle,
  MessageSquare, PlayCircle, Plus, RotateCcw, Search, ShieldCheck,
  Sparkles, Trash2,
} from 'lucide-react'

function titleFor(value) {
  return String(value || '').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function ReportContent({ value }) {
  if (value == null) return <p className="text-sm ws-muted">No analysis details yet.</p>
  if (typeof value !== 'object') return <p className="whitespace-pre-wrap text-sm leading-6 ws-title">{String(value)}</p>
  if (Array.isArray(value)) return <div className="space-y-2">{value.map((item, index) => <article key={index} className="ws-card-inset p-3"><ReportContent value={item} /></article>)}</div>
  return <div className="space-y-4">{Object.entries(value).map(([key, child]) => {
    if (child == null || child === '' || (Array.isArray(child) && !child.length)) return null
    return <section key={key}><h4 className="mb-1 text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ws-accent)' }}>{titleFor(key)}</h4><ReportContent value={child} /></section>
  })}</div>
}

export default function WorkspaceRightPanel({
  scope,
  activeTab,
  setActiveTab,
  mobilePanelOpen,
  setMobilePanelOpen,
  papers,
  allProjectPapersCount = 0,
  selectedPaperId,
  setSelectedPaperId,
  selectedPaperIds,
  togglePaperSelection,
  analyzingPaperIds,
  analyzePaper,
  uploadPaper,
  removePaper,
  onAddPapersClick,
  gaps,
  discardedGaps = [],
  activeGapId = null,
  gapDetail = null,
  gapBusy = false,
  gapAttributionMissing = false,
  selectedGapIndex,
  setSelectedGapIndex,
  report,
  reportKind,
  loading,
  runAction,
  onSwitchToProjectScope,
  onInvestigateGap,
  onGapAction,
}) {
  const isGeneralScope = scope === 'general'
  const isSelectedScope = scope === 'selected'
  const selectedPaper = papers.find((paper) => paper.id === selectedPaperId) || papers[0] || null
  const [gapFilter, setGapFilter] = useState('all')
  const [gapSearch, setGapSearch] = useState('')
  const [gapSort, setGapSort] = useState('updated_at')

  const displayedDashboardGaps = useMemo(() => {
    const pool = gapFilter === 'discarded' ? discardedGaps : gaps

    const needle = gapSearch.trim().toLowerCase()
    const filtered = pool.filter((gap) => {
      const status = String(gap.status || 'active')
      if (gapFilter === 'discarded') {
        if (status !== 'discarded' && !gap.is_discarded) return false
      } else if (gapFilter === 'all') {
        if (status === 'discarded' || gap.is_discarded) return false
      } else {
        if (status !== gapFilter || gap.is_discarded) return false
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

  const allNavigableGaps = useMemo(() => [...gaps, ...discardedGaps], [gaps, discardedGaps])
  const inspectedGap = allNavigableGaps[selectedGapIndex] || gaps[selectedGapIndex] || null
  const activeDetail = (gapDetail && inspectedGap && gapDetail.id === inspectedGap.id) ? gapDetail : inspectedGap

  function hasAction(gap, actionName) {
    if (!gap?.id) return false
    if (!Array.isArray(gap.allowed_actions)) return false
    return gap.allowed_actions.includes(actionName)
  }

  function isDevelopmentEligible(gap) {
    return Boolean(
      gap?.id &&
      gap?.status === 'verified' &&
      !gap?.is_discarded &&
      gap?.development_eligible === true &&
      gap?.approved_snapshot_id &&
      hasAction(gap, 'proceed_to_development')
    )
  }

  function needsSnapshotApprovalRecovery(gap) {
    return Boolean(
      gap?.id &&
      gap?.status === 'verified' &&
      !gap?.is_discarded &&
      !isDevelopmentEligible(gap)
    )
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

  return (
    <aside
      data-testid="workspace-right-panel"
      data-scope={scope}
      className={`${mobilePanelOpen ? 'flex' : 'hidden'} ws-panel absolute inset-x-0 bottom-0 top-0 z-20 min-h-0 min-w-0 flex-col border-t ws-border-subtle lg:static lg:flex lg:border-l lg:border-t-0`}
    >
      <div className="ws-header sticky top-0 z-10 flex h-11 shrink-0 border-b ws-border-subtle">
        {[['documents', 'Documents'], ['analysis', 'Analysis'], ['gaps', 'Gaps']].map(([id, label]) => (
          <button
            type="button"
            key={id}
            onClick={() => { setActiveTab(id); setMobilePanelOpen(false) }}
            className="relative flex-1 px-2 text-xs font-medium transition hover:text-[var(--ws-text)]"
            style={{ color: activeTab === id ? 'var(--ws-accent)' : 'var(--ws-text-secondary)' }}
          >
            {label}
            {activeTab === id && (
              <span
                className="absolute inset-x-3 bottom-0 h-0.5 rounded-full"
                style={{ backgroundColor: 'var(--ws-accent)' }}
              />
            )}
          </button>
        ))}
      </div>

      {activeTab === 'documents' ? (
        isGeneralScope ? (
          <div className="ws-scrollbar flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
            <div className="mx-auto max-w-xs text-center">
              <FileText size={24} className="mx-auto" style={{ color: 'var(--ws-accent)' }} />
              <h2 className="mt-3 text-sm font-semibold ws-title">No project documents attached</h2>
              <p className="mt-2 text-xs leading-5 ws-muted">
                General scope conversations have no project or paper context attached. Switch to Project or Selected Papers scope to work with uploaded PDFs.
              </p>
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden p-3">
            {/* Controlled scrollable document list container so long file lists never push Gap Dashboard off screen */}
            <div
              data-testid="documents-list-container"
              className="ws-card flex min-h-0 flex-col overflow-hidden"
              style={papers.length ? { flex: '0 1 46%' } : { flex: '0 0 auto' }}
            >
              <div className="flex shrink-0 items-center justify-between border-b ws-border-subtle px-3 py-2.5 text-xs font-medium ws-muted">
                <span className="flex items-center gap-2">
                  <FileText size={14} style={{ color: 'var(--ws-accent)' }} />
                  {isSelectedScope ? 'Selected Papers' : 'Documents'}
                  <span className="ws-badge rounded-full px-1.5 py-0.5 text-[10px]">{papers.length}</span>
                </span>
                <span>Status</span>
              </div>

              <div className="ws-scrollbar min-h-0 flex-1 overflow-y-auto overscroll-contain">
                {papers.map((paper) => (
                  <div
                    key={paper.id}
                    className="flex items-center gap-2 border-b ws-border-subtle px-2.5 py-2 last:border-0 transition hover:bg-[var(--ws-input-hover)]"
                    style={selectedPaper?.id === paper.id ? { backgroundColor: 'var(--ws-accent-soft)' } : undefined}
                  >
                    <input
                      type="checkbox"
                      className="ws-checkbox shrink-0"
                      checked={selectedPaperIds.includes(paper.id)}
                      onChange={() => togglePaperSelection(paper.id)}
                      aria-label={`Select ${paper.file.name} for chat scope`}
                    />
                    <button
                      type="button"
                      onClick={() => { setSelectedPaperId(paper.id); setActiveTab('analysis') }}
                      title={paper.file.name}
                      className="min-w-0 flex-1 text-left"
                    >
                      <span className="flex items-center gap-1.5 text-xs font-medium ws-title">
                        <FileText size={14} className="shrink-0 ws-subtle-text" />
                        <span className="truncate">{paper.file.name}</span>
                      </span>
                      <span className="mt-0.5 block truncate pl-[20px] text-[11px] ws-subtle-text">
                        PDF · {(paper.file.size / 1024 / 1024).toFixed(1)} MB{paper.uploadedAt ? ` · ${new Date(paper.uploadedAt).toLocaleDateString()}` : ''}
                      </span>
                      {paper.uploadError && (
                        <span className="mt-0.5 block truncate pl-[20px] text-[11px]" style={{ color: 'var(--ws-error)' }}>{paper.uploadError}</span>
                      )}
                    </button>
                    <span
                      title={paper.analysis ? 'Analysis completed' : paper.analysisStatus === 'failed' ? 'Analysis failed' : paper.serverPaperId ? 'Analysis not started' : 'Upload in progress'}
                      className="shrink-0 text-[10px] font-medium"
                      style={{
                        color: paper.analysis
                          ? 'var(--ws-success)'
                          : paper.analysisStatus === 'failed'
                            ? 'var(--ws-error)'
                            : 'var(--ws-text-muted)',
                      }}
                    >
                      {paper.analysis ? 'Analyzed' : paper.analysisStatus === 'failed' ? 'Failed' : paper.uploadStatus === 'uploading' ? `${paper.uploadProgress || 0}%` : paper.serverPaperId ? 'Ready' : 'Queued'}
                    </span>
                    <button
                      type="button"
                      onClick={() => analyzePaper(paper)}
                      disabled={!paper.serverPaperId || analyzingPaperIds.includes(paper.id) || paper.uploadStatus === 'uploading'}
                      title={paper.analysis ? 'Open existing analysis' : 'Analyze'}
                      aria-label={paper.analysis ? `Open analysis for ${paper.file.name}` : `Analyze ${paper.file.name}`}
                      className="rounded-full p-1 transition hover:bg-[var(--ws-accent-soft)] disabled:opacity-40"
                      style={{ color: 'var(--ws-accent)' }}
                    >
                      {analyzingPaperIds.includes(paper.id) ? <LoaderCircle size={15} className="animate-spin" /> : paper.analysis ? <CheckCircle2 size={15} /> : <PlayCircle size={15} />}
                    </button>
                    {paper.uploadStatus === 'failed' && (
                      <button type="button" onClick={() => uploadPaper(paper)} title="Retry upload" className="rounded p-1 text-xs" style={{ color: 'var(--ws-accent)' }}>
                        Retry
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => removePaper(paper)}
                      title="Remove from this project"
                      aria-label={`Remove ${paper.file.name}`}
                      className="rounded p-1 ws-subtle-text hover:text-[var(--ws-error)]"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
                {!papers.length && (
                  <div className="px-4 py-6 text-center">
                    <FileText size={20} className="mx-auto ws-subtle-text" />
                    <p className="mt-2 text-xs font-medium ws-muted">
                      {isSelectedScope ? 'No papers selected for this scope' : 'No project papers yet'}
                    </p>
                    <p className="mt-1 text-[11px] ws-subtle-text">
                      {isSelectedScope
                        ? (allProjectPapersCount ? 'Switch to Project scope to choose which papers are authorized here.' : 'Upload PDFs in Project scope first.')
                        : 'Upload PDFs to begin your project.'}
                    </p>
                    {isSelectedScope && onSwitchToProjectScope && (
                      <button
                        type="button"
                        onClick={onSwitchToProjectScope}
                        className="ws-btn-secondary mt-3 px-3 py-1 text-xs"
                      >
                        Choose papers in Project scope
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>

            {!isSelectedScope && (
              <button
                type="button"
                onClick={onAddPapersClick}
                className="ws-btn-ghost flex w-full shrink-0 items-center justify-center gap-2 border-dashed py-2 text-xs font-medium"
              >
                <Plus size={14} />Add papers to project
              </button>
            )}

            {/* Gap Dashboard fills all remaining vertical space and scrolls independently */}
            <section
              data-testid="gap-dashboard-container"
              className="ws-card flex min-h-0 flex-1 flex-col overflow-hidden p-3"
            >
              <div className="flex shrink-0 items-center justify-between gap-2 border-b ws-border-subtle pb-2">
                <div>
                  <h2 className="text-xs font-semibold ws-title">Gap Dashboard</h2>
                  <p className="mt-0.5 text-[10px] ws-subtle-text">
                    {gaps.length} gap{gaps.length === 1 ? '' : 's'}{discardedGaps.length ? ` · ${discardedGaps.length} discarded` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  {onGapAction && !isSelectedScope && (
                    <button
                      type="button"
                      onClick={() => onGapAction('create_related', null)}
                      title="Create new project gap"
                      className="ws-btn-ghost !min-h-7 px-2 text-[11px]"
                    >
                      <Plus size={12} /> Gap
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={!papers.length || loading}
                    onClick={() => runAction('gaps')}
                    className="ws-btn-ghost !min-h-7 px-2 text-[11px] font-medium disabled:opacity-40"
                    style={{ color: 'var(--ws-accent)' }}
                  >
                    {gaps.length ? 'Discover' : 'Analyze gaps'}
                  </button>
                </div>
              </div>

              {(gaps.length > 0 || discardedGaps.length > 0) && (
                <div className="mt-2 shrink-0 space-y-1.5">
                  <div className="flex items-center gap-1.5">
                    <div className="relative min-w-0 flex-1">
                      <Search size={11} className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 ws-subtle-text" />
                      <input
                        value={gapSearch}
                        onChange={(e) => setGapSearch(e.target.value)}
                        placeholder="Filter gaps..."
                        aria-label="Search gaps"
                        className="ws-input !min-h-7 !py-0.5 !pl-6 text-[11px]"
                      />
                    </div>
                    <select
                      aria-label="Sort gaps"
                      value={gapSort}
                      onChange={(e) => setGapSort(e.target.value)}
                      className="ws-select !min-h-7 w-24 !px-1.5 !py-0.5 text-[11px]"
                    >
                      <option value="updated_at">Recent</option>
                      <option value="confidence">Confidence</option>
                      <option value="status">Status</option>
                      <option value="title">Title</option>
                    </select>
                  </div>

                  <div className="ws-scrollbar flex items-center gap-1 overflow-x-auto pb-0.5">
                    {[
                      ['all', 'All'],
                      ['active', 'Active'],
                      ['investigating', 'Investigating'],
                      ['verified', 'Verified'],
                      ['discarded', discardedGaps.length ? `Discarded (${discardedGaps.length})` : 'Discarded'],
                    ].map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setGapFilter(key)}
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium transition ${
                          gapFilter === key ? 'ws-badge-accent' : 'ws-badge hover:border-[var(--ws-border)]'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {displayedDashboardGaps.length ? (
                <div className="ws-scrollbar mt-2 min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain pr-0.5">
                  {displayedDashboardGaps.map((gap, index) => {
                    const globalIdx = allNavigableGaps.findIndex((g) => (g.id && g.id === gap.id) || (g.gap_id && g.gap_id === gap.gap_id))
                    const targetIndex = globalIdx >= 0 ? globalIdx : index
                    const isActive = Boolean(activeGapId && gap.id === activeGapId)
                    const lifecycleStatus = gap.status || 'active'
                    const verStatus = gap.verification_status || 'unverified'
                    const suppCount = gap.supporting_evidence_count ?? (gap.evidence?.length || 0)
                    const contraCount = gap.contradicting_evidence_count ?? 0
                    const papersList = gap.originating_papers || gap.supporting_papers || []
                    return (
                      <article
                        key={gap.id || gap.gap_id || index}
                        className="ws-card-inset space-y-2 p-2.5 transition"
                        style={isActive ? { borderColor: 'var(--ws-accent)', backgroundColor: 'var(--ws-accent-soft)' } : undefined}
                      >
                        <div className="flex items-start justify-between gap-1.5">
                          <button
                            type="button"
                            onClick={() => { setSelectedGapIndex(targetIndex); setActiveTab('gaps') }}
                            className="min-w-0 flex-1 text-left"
                          >
                            <span className="block truncate text-xs font-semibold ws-title">
                              {gap.gap_title || gap.title || `Research gap ${index + 1}`}
                            </span>
                          </button>
                          <span className="ws-badge shrink-0 px-1.5 py-0.5 text-[10px] font-medium capitalize" style={statusStyle(lifecycleStatus)}>
                            {titleFor(lifecycleStatus)}
                          </span>
                        </div>

                        <p className="line-clamp-2 text-[11px] leading-4 ws-muted">
                          {gap.gap_description || gap.description || gap.why_it_matters || ''}
                        </p>

                        <div className="flex flex-wrap items-center gap-1 text-[10px]">
                          {gap.primary_dimension && (
                            <span className="ws-badge-accent rounded px-1.5 py-0.5 font-medium">
                              {titleFor(gap.primary_dimension)}
                            </span>
                          )}
                          {gap.id && (
                            <span className="ws-badge px-1.5 py-0.5">
                              {titleFor(verStatus)} · +{suppCount} / -{contraCount}
                            </span>
                          )}
                          {gap.investigation_status === 'active' && (
                            <span className="ws-badge px-1.5 py-0.5">
                              <MessageSquare size={9} className="mr-0.5 inline" /> Chat
                            </span>
                          )}
                        </div>

                        {papersList.length > 0 && (
                          <p className="truncate text-[10px] ws-subtle-text" title={papersList.join(', ')}>
                            Papers: {papersList.join(', ')}
                          </p>
                        )}

                        {gap.updated_at && (
                          <p className="text-[10px] ws-subtle-text">
                            Updated {new Date(gap.updated_at).toLocaleDateString()} · v{gap.current_version_number || 1}
                          </p>
                        )}

                        <div className="flex flex-wrap items-center gap-1 border-t ws-border-subtle pt-1.5">
                          {hasAction(gap, 'work_on_gap') && onInvestigateGap && (
                            <button
                              type="button"
                              disabled={gapBusy}
                              onClick={() => onInvestigateGap(gap)}
                              className="ws-btn-primary !min-h-6 px-2 py-0.5 text-[10px]"
                            >
                              <MessageSquare size={10} /> Work on this gap
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => { setSelectedGapIndex(targetIndex); setActiveTab('gaps') }}
                            className="ws-btn-secondary !min-h-6 px-2 py-0.5 text-[10px]"
                          >
                            View details
                          </button>
                          {isDevelopmentEligible(gap) && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('develop', gap)} className="ws-btn-primary !min-h-6 px-2 py-0.5 text-[10px]">
                              Proceed to Research Development
                            </button>
                          )}
                          {needsSnapshotApprovalRecovery(gap) && onGapAction && (
                            <button
                              type="button"
                              disabled={gapBusy}
                              onClick={() => onGapAction('finalize', gap)}
                              className="ws-btn-primary !min-h-6 px-2 py-0.5 text-[10px]"
                              style={{ backgroundColor: 'var(--ws-warning)', color: '#111111' }}
                            >
                              <ShieldCheck size={10} /> Complete Snapshot Approval
                            </button>
                          )}
                          {hasAction(gap, 'reopen') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('reopen', gap)} className="ws-btn-secondary !min-h-6 px-2 py-0.5 text-[10px]">
                              <RotateCcw size={10} /> Reopen investigation
                            </button>
                          )}
                          {hasAction(gap, 'verify') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('verify', gap)} className="ws-btn-ghost !min-h-6 px-1.5 text-[10px]">
                              <ShieldCheck size={10} /> Verify
                            </button>
                          )}
                          {hasAction(gap, 'edit') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('edit', gap)} className="ws-btn-ghost !min-h-6 px-1.5 text-[10px]">
                              Edit
                            </button>
                          )}
                          {hasAction(gap, 'split') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('split', gap)} className="ws-btn-ghost !min-h-6 px-1.5 text-[10px]">
                              Split
                            </button>
                          )}
                          {hasAction(gap, 'create_related') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('create_related', gap)} className="ws-btn-ghost !min-h-6 px-1.5 text-[10px]">
                              Related Gap
                            </button>
                          )}
                          {hasAction(gap, 'discard') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('discard', gap)} className="ws-btn-ghost !min-h-6 px-1.5 text-[10px]" title="Discard (soft delete)">
                              Discard
                            </button>
                          )}
                          {hasAction(gap, 'restore') && onGapAction && (
                            <button type="button" disabled={gapBusy} onClick={() => onGapAction('restore', gap)} className="ws-btn-secondary !min-h-6 px-2 py-0.5 text-[10px]">
                              <RotateCcw size={10} /> Restore
                            </button>
                          )}
                        </div>

                        {needsSnapshotApprovalRecovery(gap) && (
                          <div
                            className="rounded border px-2.5 py-2 text-[10px] leading-4"
                            style={{ borderColor: 'rgba(245, 158, 11, 0.45)', backgroundColor: 'rgba(245, 158, 11, 0.1)', color: 'var(--ws-text-primary)' }}
                          >
                            <p className="font-semibold" style={{ color: 'var(--ws-warning)' }}>
                              Missing Approved Immutable Snapshot
                            </p>
                            <p className="mt-0.5 ws-muted">
                              {gap.development_eligibility_reason ||
                                'This verified gap has no approved immutable snapshot yet. Review its verification evidence and click Complete Snapshot Approval before starting development.'}
                            </p>
                          </div>
                        )}
                      </article>
                    )
                  })}
                </div>
              ) : (
                <div className="flex min-h-0 flex-1 items-center">
                  <p className="text-[11px] leading-5 ws-subtle-text">
                    {gapAttributionMissing
                      ? 'Project gaps without selected-paper attribution are hidden in Selected Papers scope. Run gap analysis on your selected papers to view scoped gaps.'
                      : gapFilter === 'discarded'
                        ? 'No discarded gaps.'
                        : 'Analyze papers to view discovered research gaps here.'}
                  </p>
                </div>
              )}
            </section>
          </div>
        )
      ) : activeTab === 'analysis' ? (
        isGeneralScope ? (
          <div className="ws-scrollbar flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
            <div className="mx-auto max-w-xs text-center">
              <Sparkles size={24} className="mx-auto" style={{ color: 'var(--ws-accent)' }} />
              <h2 className="mt-3 text-sm font-semibold ws-title">Paper analysis unavailable in General scope</h2>
              <p className="mt-2 text-xs leading-5 ws-muted">
                Paper analysis reports are available in Project or Selected Papers scope. Switch scopes to inspect or generate paper analyses.
              </p>
            </div>
          </div>
        ) : (
          <div className="ws-scrollbar min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
            <div className="mb-4">
              <label className="ws-label uppercase tracking-wide" htmlFor="analysis-paper">
                Paper report
              </label>
              <select
                id="analysis-paper"
                value={selectedPaper?.id || ''}
                onChange={(event) => setSelectedPaperId(event.target.value)}
                className="ws-select w-full text-sm"
              >
                {papers.map((paper) => (
                  <option key={paper.id} value={paper.id}>
                    {paper.file.name} · {paper.analysis ? 'Analyzed' : paper.analysisStatus === 'failed' ? 'Failed' : 'Not analyzed'}
                  </option>
                ))}
              </select>
            </div>
            {reportKind.includes('Comparison') && report && !isSelectedScope ? (
              <ReportContent value={report.report ?? report} />
            ) : selectedPaper?.analysis ? (
              <ReportContent value={selectedPaper.analysis} />
            ) : selectedPaper ? (
              <div className="ws-card border-dashed p-5 text-center">
                <BookOpen size={22} className="mx-auto ws-subtle-text" />
                <p className="mt-3 text-sm ws-title">
                  {selectedPaper.analysisStatus === 'failed' ? 'Analysis failed' : 'No saved analysis yet'}
                </p>
                <button
                  type="button"
                  disabled={loading || !selectedPaper.serverPaperId || analyzingPaperIds.includes(selectedPaper.id)}
                  onClick={() => analyzePaper(selectedPaper)}
                  className="ws-btn-primary mt-3 px-3 py-1.5 text-xs"
                >
                  {analyzingPaperIds.includes(selectedPaper.id) ? 'Analyzing…' : 'Analyze paper'}
                </button>
              </div>
            ) : (
              <p className="text-sm ws-subtle-text">
                {isSelectedScope ? 'Select at least one paper in Project scope to read its analysis.' : 'Upload a paper to read its analysis.'}
              </p>
            )}
          </div>
        )
      ) : isGeneralScope ? (
        <div className="ws-scrollbar flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
          <div className="mx-auto max-w-xs text-center">
            <BookOpen size={24} className="mx-auto" style={{ color: 'var(--ws-accent)' }} />
            <h2 className="mt-3 text-sm font-semibold ws-title">Research gaps require project documents</h2>
            <p className="mt-2 text-xs leading-5 ws-muted">
              Research-gap analysis requires uploaded project documents. Switch to Project or Selected Papers scope to inspect or discover gaps.
            </p>
          </div>
        </div>
      ) : (
        <div className="ws-scrollbar min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ws-accent)' }}>Research opportunities</p>
              <h2 className="mt-1 text-base font-semibold ws-title">Gap analysis</h2>
            </div>
            <span className="text-xs ws-muted">
              {isSelectedScope ? `${papers.length} selected` : `${selectedPaperIds.length} selected`}
            </span>
          </div>
          {allNavigableGaps.length ? (
            <>
              <div className="mb-4 grid grid-cols-3 gap-2 text-center">
                {['high', 'medium', 'low'].map((level) => (
                  <div key={level} className="ws-card-inset p-2">
                    <p className="text-lg font-semibold ws-title">
                      {gaps.filter((gap) => String(gap.confidence || '').toLowerCase() === level).length}
                    </p>
                    <p className="text-[10px] capitalize ws-subtle-text">{level} confidence</p>
                  </div>
                ))}
              </div>
              <div className="ws-scrollbar mb-4 flex gap-1 overflow-x-auto pb-1">
                {allNavigableGaps.map((gap, index) => (
                  <button
                    type="button"
                    key={gap.id || gap.gap_id || index}
                    onClick={() => setSelectedGapIndex(index)}
                    className={`shrink-0 rounded-md px-2.5 py-1.5 text-[11px] font-medium transition ${
                      selectedGapIndex === index ? 'ws-badge-accent' : 'ws-btn-ghost'
                    }`}
                  >
                    {gap.external_gap_key || gap.gap_id || `Gap ${index + 1}`}
                  </button>
                ))}
              </div>
              {activeDetail && (
                <article className="space-y-3 border-b ws-border-subtle pb-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold ws-title">
                        {activeDetail.gap_title || activeDetail.title || 'Research gap'}
                      </h3>
                      <p className="mt-1 text-xs leading-5 ws-muted">
                        {activeDetail.gap_description || activeDetail.description || ''}
                      </p>
                    </div>
                    {activeDetail.status && (
                      <span className="ws-badge px-2 py-0.5 text-[10px] font-medium" style={statusStyle(activeDetail.status)}>
                        {titleFor(activeDetail.status)} · v{activeDetail.current_version_number || 1}
                      </span>
                    )}
                  </div>

                  {activeDetail.id && (
                    <div className="flex flex-wrap gap-1.5">
                      {hasAction(activeDetail, 'work_on_gap') && onInvestigateGap && (
                        <button type="button" disabled={gapBusy} onClick={() => onInvestigateGap(activeDetail)} className="ws-btn-primary !min-h-7 px-2.5 text-[11px]">
                          <MessageSquare size={12} /> Work on this gap
                        </button>
                      )}
                      {hasAction(activeDetail, 'verify') && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('verify', activeDetail)} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
                          <ShieldCheck size={12} /> Verify
                        </button>
                      )}
                      {hasAction(activeDetail, 'edit') && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('edit', activeDetail)} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
                          Edit
                        </button>
                      )}
                      {hasAction(activeDetail, 'split') && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('split', activeDetail)} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
                          <GitFork size={12} /> Split
                        </button>
                      )}
                      {hasAction(activeDetail, 'finalize') && activeDetail.status !== 'verified' && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('finalize', activeDetail)} className="ws-btn-primary !min-h-7 px-2.5 text-[11px]">
                          <Check size={12} /> Approve as Verified
                        </button>
                      )}
                      {needsSnapshotApprovalRecovery(activeDetail) && onGapAction && (
                        <button
                          type="button"
                          disabled={gapBusy}
                          onClick={() => onGapAction('finalize', activeDetail)}
                          className="ws-btn-primary !min-h-7 px-2.5 text-[11px]"
                          style={{ backgroundColor: 'var(--ws-warning)', color: '#111111' }}
                        >
                          <ShieldCheck size={12} /> Complete Snapshot Approval
                        </button>
                      )}
                      {hasAction(activeDetail, 'reopen') && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('reopen', activeDetail)} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
                          <RotateCcw size={12} /> Reopen investigation
                        </button>
                      )}
                      {isDevelopmentEligible(activeDetail) && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('develop', activeDetail)} className="ws-btn-primary !min-h-7 px-2.5 text-[11px]">
                          Proceed to Research Development
                        </button>
                      )}
                      {hasAction(activeDetail, 'restore') && onGapAction && (
                        <button type="button" disabled={gapBusy} onClick={() => onGapAction('restore', activeDetail)} className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]">
                          <RotateCcw size={12} /> Restore
                        </button>
                      )}
                    </div>
                  )}

                  {needsSnapshotApprovalRecovery(activeDetail) && (
                    <div
                      className="rounded-lg border p-3 text-xs leading-5"
                      style={{ borderColor: 'rgba(245, 158, 11, 0.45)', backgroundColor: 'rgba(245, 158, 11, 0.1)' }}
                    >
                      <p className="font-semibold" style={{ color: 'var(--ws-warning)' }}>
                        Snapshot Approval Required Before Research Development
                      </p>
                      <p className="mt-1 ws-muted">
                        {activeDetail.development_eligibility_reason ||
                          'Only verified research gaps with an approved immutable snapshot can enter hypothesis and model development. Review the evidence below and click Complete Snapshot Approval.'}
                      </p>
                    </div>
                  )}

                  {activeDetail.why_it_matters && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">Why it matters</h4>
                      <p className="mt-1 text-xs leading-5 ws-title">{activeDetail.why_it_matters}</p>
                    </section>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {activeDetail.primary_dimension && (
                      <span className="ws-badge-accent rounded-full px-2 py-0.5 text-[10px] font-medium">
                        {titleFor(activeDetail.primary_dimension)}
                      </span>
                    )}
                    {activeDetail.gap_origin && (
                      <span className="ws-badge rounded-full px-2 py-0.5 text-[10px]">
                        {titleFor(activeDetail.gap_origin)}
                      </span>
                    )}
                    {activeDetail.confidence && (
                      <span className="ws-badge rounded-full px-2 py-0.5 text-[10px]">
                        {titleFor(activeDetail.confidence)} confidence
                      </span>
                    )}
                  </div>

                  {(activeDetail.originating_papers || activeDetail.supporting_papers)?.length > 0 && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">Supporting papers</h4>
                      <ul className="mt-1 list-inside list-disc space-y-1 text-xs ws-title">
                        {(activeDetail.originating_papers || activeDetail.supporting_papers).map((paper, index) => <li key={index}>{paper}</li>)}
                      </ul>
                    </section>
                  )}

                  {activeDetail.evidence?.length > 0 && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">Evidence</h4>
                      {activeDetail.evidence.map((evidence, index) => (
                        <blockquote key={index} className="mt-2 border-l-2 pl-3 text-xs leading-5 ws-muted" style={{ borderColor: 'var(--ws-accent)' }}>
                          <p>{evidence.observation}</p>
                          <footer className="mt-1 text-[10px] ws-subtle-text">
                            {evidence.paper}{evidence.page_or_section ? ` · ${evidence.page_or_section}` : ''}
                          </footer>
                        </blockquote>
                      ))}
                    </section>
                  )}

                  {activeDetail.verification_reports?.length > 0 && (
                    <section className="space-y-2 pt-1">
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">
                        Verification Reports ({activeDetail.verification_reports.length})
                      </h4>
                      {activeDetail.verification_reports.map((vr) => (
                        <div key={vr.id} className="ws-card-inset space-y-1.5 p-2.5 text-[11px]">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold ws-title">{titleFor(vr.verification_mode)} · {titleFor(vr.verification_status)}</span>
                            <span className="ws-badge px-1.5 py-0.5 text-[10px]">+{vr.supporting_count} / -{vr.contradicting_count + (vr.potentially_solved_count || 0)}</span>
                          </div>
                          <p className="ws-muted">{vr.summary}</p>
                          {vr.recommended_revised_statement && (
                            <p className="ws-title"><span className="font-medium">Suggested revision:</span> {vr.recommended_revised_statement}</p>
                          )}
                          {(vr.evidence || []).map((ev) => (
                            <div key={ev.id} className="rounded border ws-border-subtle p-1.5 text-[10px]">
                              <div className="flex items-center justify-between gap-1 font-medium ws-title">
                                <span className="truncate">{ev.source_title}</span>
                                <span className="ws-badge px-1 py-0">{ev.classification}</span>
                              </div>
                              <p className="mt-0.5 ws-muted">{ev.explanation}</p>
                              <p className="mt-0.5 truncate ws-subtle-text">{ev.source_identifier_or_url}</p>
                            </div>
                          ))}
                        </div>
                      ))}
                    </section>
                  )}

                  {activeDetail.versions?.length > 0 && (
                    <section className="space-y-1 pt-1">
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">
                        Version History ({activeDetail.versions.length})
                      </h4>
                      {activeDetail.versions.map((ver) => (
                        <div key={ver.id} className="ws-card-inset flex items-center justify-between gap-2 px-2.5 py-1.5 text-[10px]">
                          <span className="truncate ws-title">v{ver.version_number} · {titleFor(ver.change_type)}</span>
                          <span className="ws-subtle-text">{ver.change_reason || 'Saved'}</span>
                        </div>
                      ))}
                    </section>
                  )}

                  {activeDetail.decisions?.length > 0 && (
                    <section className="space-y-1 pt-1">
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide ws-subtle-text">
                        Decision Log ({activeDetail.decisions.length})
                      </h4>
                      {activeDetail.decisions.slice(0, 6).map((dec) => (
                        <div key={dec.id} className="ws-card-inset px-2.5 py-1.5 text-[10px]">
                          <span className="font-medium ws-title">{titleFor(dec.decision_type)}</span>
                          <span className="ws-muted"> ({dec.from_status} → {dec.to_status})</span>
                          {dec.reason && <p className="mt-0.5 ws-subtle-text">{dec.reason}</p>}
                        </div>
                      ))}
                    </section>
                  )}
                </article>
              )}
              {report?.report?.proposed_research_opportunities?.length > 0 && (
                <section className="mt-4">
                  <h3 className="text-xs font-semibold ws-title">Research opportunities</h3>
                  {report.report.proposed_research_opportunities.map((opportunity, index) => (
                    <article key={index} className="border-b ws-border-subtle py-3">
                      <p className="text-xs font-medium ws-title">{opportunity.research_question}</p>
                      <p className="mt-1 text-xs leading-5 ws-muted">{opportunity.proposed_approach}</p>
                      {opportunity.expected_contribution && (
                        <p className="mt-1 text-[11px] ws-subtle-text">Expected contribution: {opportunity.expected_contribution}</p>
                      )}
                    </article>
                  ))}
                </section>
              )}
              {report?.report?.overall_conclusion && (
                <p className="mt-4 text-xs leading-5 ws-muted">{report.report.overall_conclusion}</p>
              )}
            </>
          ) : (
            <div className="py-10 text-center">
              <p className="text-sm ws-muted">
                {gapAttributionMissing ? 'No gaps attributed to selected papers' : 'No gap report loaded'}
              </p>
              <p className="mt-1 text-xs ws-subtle-text">
                {gapAttributionMissing
                  ? 'Existing project gaps do not include reliable attribution for your selected papers, so unfiltered project gaps are hidden. Run gap analysis for the selected papers to view scoped results.'
                  : 'Run the project gap analyzer using selected documents.'}
              </p>
              <button
                type="button"
                disabled={!papers.length || loading}
                onClick={() => runAction('gaps')}
                className="ws-btn-primary mt-3 px-3 py-1.5 text-xs"
              >
                {loading ? 'Analyzing…' : 'Analyze research gaps'}
              </button>
            </div>
          )}
        </div>
      )}
    </aside>
  )
}
