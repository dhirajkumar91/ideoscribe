import {
  BookOpen, CheckCircle2, FileText, LoaderCircle,
  PlayCircle, Plus, Sparkles, Trash2,
} from 'lucide-react'

function titleFor(value) {
  return String(value || '').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function ReportContent({ value }) {
  if (value == null) return <p className="text-sm text-slate-400">No analysis details yet.</p>
  if (typeof value !== 'object') return <p className="whitespace-pre-wrap text-sm leading-6 text-slate-300">{String(value)}</p>
  if (Array.isArray(value)) return <div className="space-y-2">{value.map((item, index) => <article key={index} className="rounded-lg border border-white/10 bg-white/[0.035] p-3"><ReportContent value={item} /></article>)}</div>
  return <div className="space-y-4">{Object.entries(value).map(([key, child]) => {
    if (child == null || child === '' || (Array.isArray(child) && !child.length)) return null
    return <section key={key}><h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-cyan-300">{titleFor(key)}</h4><ReportContent value={child} /></section>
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
  gapAttributionMissing = false,
  selectedGapIndex,
  setSelectedGapIndex,
  report,
  reportKind,
  loading,
  runAction,
  onSwitchToProjectScope,
}) {
  const isGeneralScope = scope === 'general'
  const isSelectedScope = scope === 'selected'
  const selectedPaper = papers.find((paper) => paper.id === selectedPaperId) || papers[0] || null

  return (
    <aside
      data-testid="workspace-right-panel"
      data-scope={scope}
      className={`${mobilePanelOpen ? 'flex' : 'hidden'} absolute inset-x-0 bottom-0 top-0 z-20 min-h-0 min-w-0 flex-col border-t border-white/10 bg-[#0f1527] lg:static lg:flex lg:border-l lg:border-t-0`}
    >
      <div className="sticky top-0 z-10 flex h-12 shrink-0 border-b border-white/10 bg-[#0f1527]">
        {[['documents', 'Documents'], ['analysis', 'Analysis'], ['gaps', 'Gaps']].map(([id, label]) => (
          <button
            type="button"
            key={id}
            onClick={() => { setActiveTab(id); setMobilePanelOpen(false) }}
            className={`relative flex-1 px-2 text-xs font-medium transition ${activeTab === id ? 'text-violet-300' : 'text-slate-400 hover:text-slate-200'}`}
          >
            {label}
            {activeTab === id && <span className="absolute inset-x-2 bottom-0 h-0.5 bg-violet-400" />}
          </button>
        ))}
      </div>

      {activeTab === 'documents' ? (
        isGeneralScope ? (
          <div className="flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
            <div className="mx-auto max-w-xs text-center">
              <FileText size={24} className="mx-auto text-cyan-300" />
              <h2 className="mt-3 text-sm font-semibold text-slate-100">No project documents attached</h2>
              <p className="mt-2 text-xs leading-5 text-slate-400">
                General scope conversations have no project or paper context attached. Switch to Project or Selected Papers scope to work with uploaded PDFs.
              </p>
            </div>
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3">
            <div className="flex items-center justify-between rounded-t-xl border border-slate-700 bg-slate-800/80 px-3 py-3 text-xs font-medium text-slate-300">
              <span className="flex items-center gap-2">
                <FileText size={14} />
                {isSelectedScope ? 'Selected Papers' : 'Paper'} <span className="text-cyan-300">↑</span>
              </span>
              <span>Status</span>
            </div>
            <div className="rounded-b-xl border-x border-b border-slate-700">
              {papers.map((paper) => (
                <div
                  key={paper.id}
                  className={`flex items-center gap-2 border-b border-white/[0.06] px-2 py-2.5 last:border-0 ${selectedPaper?.id === paper.id ? 'bg-violet-400/[0.08]' : 'hover:bg-white/[0.03]'}`}
                >
                  <input
                    type="checkbox"
                    checked={selectedPaperIds.includes(paper.id)}
                    onChange={() => togglePaperSelection(paper.id)}
                    aria-label={`Select ${paper.file.name} for chat scope`}
                  />
                  <button
                    type="button"
                    onClick={() => { setSelectedPaperId(paper.id); setActiveTab('analysis') }}
                    className="min-w-0 flex-1 text-left"
                  >
                    <span className="flex items-center gap-2 text-sm text-slate-200">
                      <FileText size={15} className="shrink-0 text-slate-500" />
                      <span className="truncate">{paper.file.name}</span>
                    </span>
                    <span className="mt-1 block truncate pl-[23px] text-[11px] text-slate-500">
                      PDF · {(paper.file.size / 1024 / 1024).toFixed(1)} MB{paper.uploadedAt ? ` · ${new Date(paper.uploadedAt).toLocaleDateString()}` : ''}
                    </span>
                    {paper.uploadError && (
                      <span className="mt-1 block truncate pl-[23px] text-[11px] text-rose-300">{paper.uploadError}</span>
                    )}
                  </button>
                  <span
                    title={paper.analysis ? 'Analysis completed' : paper.analysisStatus === 'failed' ? 'Analysis failed' : paper.serverPaperId ? 'Analysis not started' : 'Upload in progress'}
                    className={`shrink-0 text-[10px] ${paper.analysis ? 'text-emerald-300' : paper.analysisStatus === 'failed' ? 'text-rose-300' : 'text-slate-500'}`}
                  >
                    {paper.analysis ? 'Analyzed' : paper.analysisStatus === 'failed' ? 'Failed' : paper.uploadStatus === 'uploading' ? `${paper.uploadProgress || 0}%` : paper.serverPaperId ? 'Ready' : 'Queued'}
                  </span>
                  <button
                    type="button"
                    onClick={() => analyzePaper(paper)}
                    disabled={!paper.serverPaperId || analyzingPaperIds.includes(paper.id) || paper.uploadStatus === 'uploading'}
                    title={paper.analysis ? 'Open existing analysis' : 'Analyze'}
                    aria-label={paper.analysis ? `Open analysis for ${paper.file.name}` : `Analyze ${paper.file.name}`}
                    className="rounded-full p-1.5 text-violet-300 transition hover:bg-violet-400/15 hover:text-violet-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400 disabled:opacity-40"
                  >
                    {analyzingPaperIds.includes(paper.id) ? <LoaderCircle size={17} className="animate-spin" /> : paper.analysis ? <CheckCircle2 size={17} /> : <PlayCircle size={17} />}
                  </button>
                  {paper.uploadStatus === 'failed' && (
                    <button type="button" onClick={() => uploadPaper(paper)} title="Retry upload" className="rounded p-1 text-xs text-cyan-300">
                      Retry
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => removePaper(paper)}
                    title="Remove from this project"
                    aria-label={`Remove ${paper.file.name}`}
                    className="rounded p-1 text-slate-500 hover:bg-rose-400/10 hover:text-rose-300"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
              {!papers.length && (
                <div className="px-4 py-10 text-center">
                  <FileText size={22} className="mx-auto text-slate-600" />
                  <p className="mt-3 text-sm text-slate-400">
                    {isSelectedScope ? 'No papers selected for this scope' : 'No project papers yet'}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {isSelectedScope
                      ? (allProjectPapersCount ? 'Switch to Project scope to choose which papers are authorized here.' : 'Upload PDFs in Project scope first.')
                      : 'Upload PDFs to begin your project.'}
                  </p>
                  {isSelectedScope && onSwitchToProjectScope && (
                    <button
                      type="button"
                      onClick={onSwitchToProjectScope}
                      className="mt-3 rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-violet-300 hover:border-violet-400/40"
                    >
                      Choose papers in Project scope
                    </button>
                  )}
                </div>
              )}
            </div>

            {!isSelectedScope && (
              <button
                type="button"
                onClick={onAddPapersClick}
                className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 py-3 text-xs font-medium text-slate-400 hover:border-cyan-400/50 hover:text-cyan-300"
              >
                <Plus size={15} />Add papers to project
              </button>
            )}

            <section className="mt-3 rounded-xl border border-slate-700 bg-[#121a2d]/95 p-3">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-xs font-semibold text-slate-200">Gap Dashboard</h2>
                  <p className="mt-0.5 text-[10px] text-slate-500">{gaps.length} identified</p>
                </div>
                <button
                  type="button"
                  disabled={!papers.length || loading}
                  onClick={() => runAction('gaps')}
                  className="rounded-md px-2 py-1 text-[10px] font-medium text-violet-300 hover:bg-violet-400/10 disabled:opacity-40"
                >
                  {gaps.length ? 'Refresh' : 'Analyze gaps'}
                </button>
              </div>
              {gaps.length ? (
                <div className="mt-2 max-h-40 space-y-1.5 overflow-y-auto">
                  {gaps.slice(0, 5).map((gap, index) => (
                    <button
                      type="button"
                      key={gap.gap_id || index}
                      onClick={() => { setSelectedGapIndex(index); setActiveTab('gaps') }}
                      className="w-full rounded-lg border border-white/[0.06] px-2.5 py-2 text-left hover:bg-white/[0.04]"
                    >
                      <span className="block truncate text-[11px] font-medium text-slate-200">
                        {gap.gap_title || gap.title || `Research gap ${index + 1}`}
                      </span>
                      <span className="mt-0.5 line-clamp-2 block text-[10px] leading-4 text-slate-500">
                        {gap.gap_description || gap.description || gap.why_it_matters || ''}
                      </span>
                      {gap.primary_dimension && (
                        <span className="mt-1 inline-block text-[9px] text-violet-300">{titleFor(gap.primary_dimension)}</span>
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="mt-2 text-[11px] leading-4 text-slate-500">
                  {gapAttributionMissing
                    ? 'Project gaps without selected-paper attribution are hidden in Selected Papers scope. Run gap analysis on your selected papers to view scoped gaps.'
                    : 'Analyze selected papers to see the gap summary here.'}
                </p>
              )}
            </section>
          </div>
        )
      ) : activeTab === 'analysis' ? (
        isGeneralScope ? (
          <div className="flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
            <div className="mx-auto max-w-xs text-center">
              <Sparkles size={24} className="mx-auto text-cyan-300" />
              <h2 className="mt-3 text-sm font-semibold text-slate-100">Paper analysis unavailable in General scope</h2>
              <p className="mt-2 text-xs leading-5 text-slate-400">
                Paper analysis reports are available in Project or Selected Papers scope. Switch scopes to inspect or generate paper analyses.
              </p>
            </div>
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
            <div className="mb-4">
              <label className="text-[11px] font-medium uppercase tracking-wide text-slate-500" htmlFor="analysis-paper">
                Paper report
              </label>
              <select
                id="analysis-paper"
                value={selectedPaper?.id || ''}
                onChange={(event) => setSelectedPaperId(event.target.value)}
                className="mt-1 w-full rounded-lg border border-white/10 bg-slate-900 px-3 py-2 text-sm text-slate-200"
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
              <div className="rounded-xl border border-dashed border-white/10 p-5 text-center">
                <BookOpen size={22} className="mx-auto text-slate-600" />
                <p className="mt-3 text-sm text-slate-300">
                  {selectedPaper.analysisStatus === 'failed' ? 'Analysis failed' : 'No saved analysis yet'}
                </p>
                <button
                  type="button"
                  disabled={loading || !selectedPaper.serverPaperId || analyzingPaperIds.includes(selectedPaper.id)}
                  onClick={() => analyzePaper(selectedPaper)}
                  className="mt-3 rounded-lg bg-violet-500/15 px-3 py-2 text-xs font-semibold text-violet-300 hover:bg-violet-500/25 disabled:opacity-50"
                >
                  {analyzingPaperIds.includes(selectedPaper.id) ? 'Analyzing…' : 'Analyze paper'}
                </button>
              </div>
            ) : (
              <p className="text-sm text-slate-500">
                {isSelectedScope ? 'Select at least one paper in Project scope to read its analysis.' : 'Upload a paper to read its analysis.'}
              </p>
            )}
          </div>
        )
      ) : isGeneralScope ? (
        <div className="flex min-h-0 flex-1 flex-col justify-center overflow-y-auto p-6">
          <div className="mx-auto max-w-xs text-center">
            <BookOpen size={24} className="mx-auto text-cyan-300" />
            <h2 className="mt-3 text-sm font-semibold text-slate-100">Research gaps require project documents</h2>
            <p className="mt-2 text-xs leading-5 text-slate-400">
              Research-gap analysis requires uploaded project documents. Switch to Project or Selected Papers scope to inspect or discover gaps.
            </p>
          </div>
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-violet-300">Research opportunities</p>
              <h2 className="mt-1 text-base font-semibold text-white">Gap analysis</h2>
            </div>
            <span className="text-xs text-slate-400">
              {isSelectedScope ? `${papers.length} selected` : `${selectedPaperIds.length} selected`}
            </span>
          </div>
          {gaps.length ? (
            <>
              <div className="mb-4 grid grid-cols-3 gap-2 text-center">
                {['high', 'medium', 'low'].map((level) => (
                  <div key={level} className="rounded-lg bg-white/[0.04] p-2">
                    <p className="text-lg font-semibold text-slate-100">
                      {gaps.filter((gap) => String(gap.confidence || '').toLowerCase() === level).length}
                    </p>
                    <p className="text-[10px] capitalize text-slate-500">{level} confidence</p>
                  </div>
                ))}
              </div>
              <div className="mb-4 flex gap-1 overflow-x-auto">
                {gaps.map((gap, index) => (
                  <button
                    type="button"
                    key={gap.gap_id || index}
                    onClick={() => setSelectedGapIndex(index)}
                    className={`shrink-0 rounded-md px-2 py-1.5 text-[10px] ${selectedGapIndex === index ? 'bg-violet-500/15 text-violet-300' : 'text-slate-400 hover:bg-white/[0.05]'}`}
                  >
                    {gap.gap_id || `Gap ${index + 1}`}
                  </button>
                ))}
              </div>
              {gaps[selectedGapIndex] && (
                <article className="space-y-3 border-b border-white/[0.08] pb-4">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-100">
                      {gaps[selectedGapIndex].gap_title || gaps[selectedGapIndex].title || 'Research gap'}
                    </h3>
                    <p className="mt-1 text-xs leading-5 text-slate-400">
                      {gaps[selectedGapIndex].gap_description || gaps[selectedGapIndex].description || ''}
                    </p>
                  </div>
                  {gaps[selectedGapIndex].why_it_matters && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Why it matters</h4>
                      <p className="mt-1 text-xs leading-5 text-slate-300">{gaps[selectedGapIndex].why_it_matters}</p>
                    </section>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {gaps[selectedGapIndex].primary_dimension && (
                      <span className="rounded-full bg-violet-400/10 px-2 py-1 text-[10px] text-violet-300">
                        {titleFor(gaps[selectedGapIndex].primary_dimension)}
                      </span>
                    )}
                    {gaps[selectedGapIndex].gap_origin && (
                      <span className="rounded-full bg-white/[0.05] px-2 py-1 text-[10px] text-slate-400">
                        {titleFor(gaps[selectedGapIndex].gap_origin)}
                      </span>
                    )}
                    {gaps[selectedGapIndex].confidence && (
                      <span className="rounded-full bg-white/[0.05] px-2 py-1 text-[10px] text-slate-400">
                        {titleFor(gaps[selectedGapIndex].confidence)} confidence
                      </span>
                    )}
                  </div>
                  {gaps[selectedGapIndex].supporting_papers?.length > 0 && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Supporting papers</h4>
                      <ul className="mt-1 list-inside list-disc space-y-1 text-xs text-slate-300">
                        {gaps[selectedGapIndex].supporting_papers.map((paper, index) => <li key={index}>{paper}</li>)}
                      </ul>
                    </section>
                  )}
                  {gaps[selectedGapIndex].evidence?.length > 0 && (
                    <section>
                      <h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Evidence</h4>
                      {gaps[selectedGapIndex].evidence.map((evidence, index) => (
                        <blockquote key={index} className="mt-2 border-l-2 border-violet-400/50 pl-3 text-xs leading-5 text-slate-400">
                          <p>{evidence.observation}</p>
                          <footer className="mt-1 text-[10px] text-slate-500">
                            {evidence.paper}{evidence.page_or_section ? ` · ${evidence.page_or_section}` : ''}
                          </footer>
                        </blockquote>
                      ))}
                    </section>
                  )}
                </article>
              )}
              {report?.report?.proposed_research_opportunities?.length > 0 && (
                <section className="mt-4">
                  <h3 className="text-xs font-semibold text-slate-200">Research opportunities</h3>
                  {report.report.proposed_research_opportunities.map((opportunity, index) => (
                    <article key={index} className="border-b border-white/[0.07] py-3">
                      <p className="text-xs font-medium text-slate-200">{opportunity.research_question}</p>
                      <p className="mt-1 text-xs leading-5 text-slate-400">{opportunity.proposed_approach}</p>
                      {opportunity.expected_contribution && (
                        <p className="mt-1 text-[11px] text-slate-500">Expected contribution: {opportunity.expected_contribution}</p>
                      )}
                    </article>
                  ))}
                </section>
              )}
              {report?.report?.overall_conclusion && (
                <p className="mt-4 text-xs leading-5 text-slate-400">{report.report.overall_conclusion}</p>
              )}
            </>
          ) : (
            <div className="py-10 text-center">
              <p className="text-sm text-slate-400">
                {gapAttributionMissing ? 'No gaps attributed to selected papers' : 'No gap report loaded'}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {gapAttributionMissing
                  ? 'Existing project gaps do not include reliable attribution for your selected papers, so unfiltered project gaps are hidden. Run gap analysis for the selected papers to view scoped results.'
                  : 'Run the project gap analyzer using selected documents.'}
              </p>
              <button
                type="button"
                disabled={!papers.length || loading}
                onClick={() => runAction('gaps')}
                className="mt-3 rounded-lg bg-violet-500/15 px-3 py-2 text-xs font-semibold text-violet-300 disabled:opacity-50"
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
