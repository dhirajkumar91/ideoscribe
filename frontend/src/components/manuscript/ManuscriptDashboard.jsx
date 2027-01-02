import { useEffect, useState } from 'react'
import { FileText, Menu, Plus } from 'lucide-react'
import { useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import ThemeToggle from '../ThemeToggle'
import TokenUsageIndicator from '../TokenUsageIndicator'
import ResearchSubNav from '../ui/ResearchSubNav'
import StepGuide from '../journey/StepGuide'
import { dashboardGuide } from '../../utils/stageGuide'
import CitationManager from './CitationManager'
import ClaimValidationPanel from './ClaimValidationPanel'
import CreateManuscriptDialog from './CreateManuscriptDialog'
import EvidenceExplorer from './EvidenceExplorer'
import FigureManager from './FigureManager'
import ManuscriptDiffViewer from './ManuscriptDiffViewer'
import ManuscriptEditor from './ManuscriptEditor'
import ManuscriptExportDialog from './ManuscriptExportDialog'
import ManuscriptList from './ManuscriptList'
import ManuscriptValidationDashboard from './ManuscriptValidationDashboard'
import ManuscriptVersionHistory from './ManuscriptVersionHistory'
import PaperGenerationPanel from './PaperGenerationPanel'
import PaperVisualsPanel from './PaperVisualsPanel'
import ReviewerCommentsPanel from './ReviewerCommentsPanel'
import TableManager from './TableManager'
import WritePaperDialog from './WritePaperDialog'
import WritePaperStart from './WritePaperStart'
import {
  approveManuscript,
  compareVersions,
  createManuscript,
  downloadDraft,
  downloadExport,
  exportManuscript,
  generateFigure,
  generateOutline,
  generateSection,
  generateTable,
  getManuscriptBundle,
  getManuscriptEvidence,
  listProjectManuscripts,
  patchCitation,
  patchOutline,
  patchSection,
  refreshManuscriptEvidence,
  regeneratePaperSection,
  rejectManuscript,
  restoreVersion,
  rewriteSection,
  validateCitations,
  validateManuscript,
} from '../../services/manuscriptService'
import { listProjectGaps, listProjectPapers, syncProject } from '../../services/researchWorkspaceService'

export default function ManuscriptDashboard() {
  const { projectId } = useParams()
  const [searchParams] = useSearchParams()
  const requestedId = searchParams.get('m') || ''
  const { projects = [], openMobileMenu } = useOutletContext() || {}
  const project = projects.find((item) => item.id === projectId)

  const [manuscripts, setManuscripts] = useState([])
  const [selectedId, setSelectedId] = useState('')
  const [bundle, setBundle] = useState(null)
  const [evidenceState, setEvidenceState] = useState(null)
  const [selectedSectionId, setSelectedSectionId] = useState('')
  const [citationReport, setCitationReport] = useState(null)
  const [comparison, setComparison] = useState(null)
  const [activeTab, setActiveTab] = useState('editor')
  const [createOpen, setCreateOpen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [permissionDenied, setPermissionDenied] = useState(false)
  // Starting a paper from a confirmed gap: the project's gaps and paper count, the chooser, the dialog.
  const [gaps, setGaps] = useState([])
  const [gapsLoading, setGapsLoading] = useState(true)
  const [paperCount, setPaperCount] = useState(0)
  const [chooserOpen, setChooserOpen] = useState(false)
  const [writeGap, setWriteGap] = useState(null)

  async function reloadBundle(manuscriptId) {
    const [b, ev] = await Promise.all([
      getManuscriptBundle(manuscriptId),
      getManuscriptEvidence(manuscriptId),
    ])
    setBundle(b)
    setEvidenceState(ev)
    if (b.sections?.length && !b.sections.some((s) => s.section_id === selectedSectionId)) {
      setSelectedSectionId(b.sections[0].section_id)
    }
  }

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true)
      setError('')
      setPermissionDenied(false)
      try {
        if (project) await syncProject(project)
        // Gaps and papers only help start a paper: their failure never blocks the page.
        Promise.all([
          listProjectGaps(projectId).catch(() => ({ items: [] })),
          listProjectPapers(projectId).catch(() => ({ items: [] })),
        ]).then(([gapRes, paperRes]) => {
          if (!active) return
          setGaps(gapRes?.items || [])
          setPaperCount((paperRes?.items || []).length)
          setGapsLoading(false)
        })
        const res = await listProjectManuscripts(projectId)
        if (!active) return
        const items = res.manuscripts || []
        setManuscripts(items)
        if (items.length) {
          // "?m=<id>" opens a specific manuscript, e.g. a paper just started from a research gap.
          setSelectedId(items.some((m) => m.id === requestedId) ? requestedId : items[0].id)
        }
      } catch (err) {
        if (!active) return
        if (err.status === 401 || err.status === 403) setPermissionDenied(true)
        setError(err.message || 'Could not load project manuscripts.')
      } finally {
        if (active) setLoading(false)
      }
    }
    if (projectId) load()
    return () => { active = false }
  }, [projectId]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!selectedId) return
    let active = true
    Promise.all([getManuscriptBundle(selectedId), getManuscriptEvidence(selectedId)])
      .then(([b, ev]) => {
        if (!active) return
        setBundle(b)
        setEvidenceState(ev)
        if (b.sections?.length && !b.sections.some((s) => s.section_id === selectedSectionId)) {
          setSelectedSectionId(b.sections[0].section_id)
        }
      })
      .catch((err) => {
        if (active) setError(err.message || 'Could not load manuscript bundle.')
      })
    return () => { active = false }
  }, [selectedId]) // eslint-disable-line react-hooks/exhaustive-deps

  async function runAction(fn) {
    setBusy(true)
    setError('')
    try {
      await fn()
      if (selectedId) await reloadBundle(selectedId)
    } catch (err) {
      setError(err.message || 'Manuscript operation failed.')
    } finally {
      setBusy(false)
    }
  }

  const sections = bundle?.sections || []
  const activeSection = sections.find((s) => s.section_id === selectedSectionId) || sections[0] || null
  const generationState = bundle?.manuscript?.generation_state
  const isGapPaper = generationState?.kind === 'gap_proposal'

  async function handlePaperProgress(res) {
    if (!selectedId) return
    await reloadBundle(selectedId)
    if (res?.state?.status !== 'running') {
      // Title and status change when the paper finishes; refresh the list on the left.
      const list = await listProjectManuscripts(projectId).catch(() => null)
      if (list) setManuscripts(list.manuscripts || [])
    }
  }

  return (
    <div className="research-shell ws-shell flex h-full min-h-0 flex-col">
      <header className="ws-header shrink-0 px-4 py-2.5 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            {openMobileMenu && (
              <button
                type="button"
                onClick={openMobileMenu}
                className="ws-btn-ghost p-1.5 lg:hidden"
                aria-label="Open navigation menu"
              >
                <Menu size={18} />
              </button>
            )}
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="truncate text-sm font-semibold ws-title">
                  {project?.name || projectId}
                </h1>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setChooserOpen((value) => !value)}
              aria-expanded={chooserOpen || !manuscripts.length}
              className="ws-btn-primary px-3 py-1.5 text-xs"
            >
              <FileText size={13} /> Write a paper
            </button>
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              title="An empty manuscript drafted from the project's recorded results and experiments"
              className="ws-btn-secondary px-3 py-1.5 text-xs"
            >
              <Plus size={13} /> Blank manuscript
            </button>
            <TokenUsageIndicator projectId={projectId} scope="project" />
            <ThemeToggle />
          </div>
          <div className="w-full">
            <ResearchSubNav projectId={projectId} activeKey="manuscripts" />
          </div>
        </div>
      </header>

      {error && (
        <div className="mx-4 mt-3 ws-alert-error sm:mx-5">
          {permissionDenied ? 'Permission denied: you do not own this project.' : error}
        </div>
      )}

      <div className="ws-scrollbar grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-auto p-4 sm:p-5 lg:grid-cols-[270px_minmax(0,1fr)]">
        <aside className="space-y-3">
          <ManuscriptList manuscripts={manuscripts} selectedId={selectedId} onSelect={setSelectedId} />
        </aside>

        <main className="space-y-4">
          <StepGuide guide={dashboardGuide('manuscripts', { manuscripts: manuscripts.length })} />
          {!loading && (chooserOpen || !manuscripts.length) && (
            <WritePaperStart
              projectId={projectId}
              gaps={gaps}
              paperCount={paperCount}
              loading={gapsLoading}
              onWrite={setWriteGap}
            />
          )}
          {loading ? (
            <div className="text-xs ws-muted">Loading manuscripts...</div>
          ) : !manuscripts.length ? null : !bundle?.manuscript ? (
            <div className="rounded-xl border border-dashed ws-border p-6 text-xs ws-muted">
              Pick a paper on the left, or click “Write a paper” to start one.
            </div>
          ) : (
            <>
              {isGapPaper && (
                <PaperGenerationPanel
                  key={bundle.manuscript.id}
                  manuscriptId={bundle.manuscript.id}
                  state={generationState}
                  onProgress={handlePaperProgress}
                />
              )}
              <div className="flex flex-wrap gap-1.5 border-b ws-border-subtle pb-2.5 text-xs">
                {[
                  ['editor', '1. Write'],
                  ['evidence', '2. Sources'],
                  ['integrity', '3. Check facts & citations'],
                  ['artifacts', '4. Figures & tables'],
                  ['export', '5. Review & export'],
                  ['versions', 'History'],
                ].map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setActiveTab(key)}
                    className={`ws-nav-pill ${activeTab === key ? 'ws-nav-pill-active' : ''}`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {activeTab === 'editor' && (
                <ManuscriptEditor
                  sections={sections}
                  selectedSectionId={selectedSectionId}
                  onSelectSection={setSelectedSectionId}
                  onGenerateOutline={(includePlanned) => runAction(() => generateOutline(selectedId, { include_planned_sections: includePlanned }))}
                  onSaveOutline={(nextSections) => runAction(() => patchOutline(selectedId, nextSections))}
                  onGenerateSection={(sectionId) => runAction(() => (
                    isGapPaper
                      ? regeneratePaperSection(selectedId, sectionId)
                      : generateSection(selectedId, sectionId, { save_as_suggestion: false })
                  ))}
                  onRewriteSection={(sectionId, mode) => runAction(() => rewriteSection(selectedId, sectionId, { mode, save_as_suggestion: true }))}
                  onSaveSectionEdit={(sectionId, patch) => runAction(() => patchSection(selectedId, sectionId, patch))}
                  onSuggestionAction={(sectionId, action, confirmReplace) =>
                    runAction(() => patchSection(selectedId, sectionId, { suggestion_action: action, confirm_replace_researcher_text: confirmReplace }))
                  }
                  busy={busy}
                />
              )}

              {activeTab === 'evidence' && (
                <EvidenceExplorer
                  manuscript={bundle.manuscript}
                  coverage={evidenceState?.coverage}
                  records={evidenceState?.records || []}
                  staleness={bundle.staleness}
                  onRefreshEvidence={() => runAction(() => refreshManuscriptEvidence(selectedId))}
                  refreshing={busy}
                />
              )}

              {activeTab === 'integrity' && (
                <div className="space-y-4">
                  <ClaimValidationPanel
                    claims={bundle.claims || []}
                    onValidateClaims={() => runAction(() => validateManuscript(selectedId))}
                    validating={busy}
                  />
                  <CitationManager
                    citations={bundle.citations || []}
                    citationStyle={bundle.manuscript.citation_style}
                    validationReport={citationReport}
                    onValidateCitations={() => runAction(async () => {
                      const res = await validateCitations(selectedId, { renumber_ieee: true })
                      setCitationReport(res)
                    })}
                    onUpdateCitation={(citationId, payload) => runAction(() => patchCitation(selectedId, citationId, payload))}
                    validating={busy}
                  />
                </div>
              )}

              {activeTab === 'artifacts' && (
                <div className="space-y-4">
                  {isGapPaper && (
                    <PaperVisualsPanel
                      manuscriptId={bundle.manuscript.id}
                      visuals={generationState?.visuals || []}
                      citations={bundle.citations || []}
                      sections={sections}
                      refreshKey={generationState?.updated_at}
                    />
                  )}
                  <FigureManager
                    artifacts={bundle.artifacts || []}
                    onGenerateFigure={(payload) => runAction(() => generateFigure(selectedId, payload))}
                    busy={busy}
                  />
                  <TableManager
                    artifacts={bundle.artifacts || []}
                    onGenerateTable={(payload) => runAction(() => generateTable(selectedId, payload))}
                    busy={busy}
                  />
                </div>
              )}

              {activeTab === 'versions' && (
                <div className="space-y-4">
                  <ManuscriptVersionHistory
                    versions={bundle.versions || []}
                    currentVersionId={bundle.manuscript.current_version_id}
                    onRestore={(versionId) => runAction(() => restoreVersion(selectedId, versionId))}
                    busy={busy}
                  />
                  <ManuscriptDiffViewer
                    versions={bundle.versions || []}
                    comparison={comparison}
                    onCompare={(bId, tId) => runAction(async () => {
                      const cmp = await compareVersions(selectedId, bId, tId)
                      setComparison(cmp)
                    })}
                    busy={busy}
                  />
                </div>
              )}

              {activeTab === 'export' && (
                <div className="space-y-4">
                  <ManuscriptValidationDashboard
                    manuscript={bundle.manuscript}
                    claims={bundle.claims || []}
                    citationReport={citationReport}
                    staleness={bundle.staleness}
                    onApprove={(confirmOutdated) => runAction(() => approveManuscript(selectedId, { confirm_outdated_evidence: confirmOutdated }))}
                    onReject={(comment) => runAction(() => rejectManuscript(selectedId, { comment }))}
                    busy={busy}
                  />
                  <ReviewerCommentsPanel
                    section={activeSection}
                    onAddComment={(sectionId, comment) => runAction(() => patchSection(selectedId, sectionId, { reviewer_comment: comment }))}
                    busy={busy}
                  />
                  <ManuscriptExportDialog
                    manuscript={bundle.manuscript}
                    exportsList={bundle.exports || []}
                    supportedFormats={bundle.supported_export_formats}
                    onExport={(payload) => runAction(() => exportManuscript(selectedId, payload))}
                    onDownload={(exportRecord) => downloadExport(selectedId, exportRecord).catch((err) => setError(err.message))}
                    onDownloadDraft={(fmt) => downloadDraft(selectedId, fmt).catch((err) => setError(err.message))}
                    busy={busy}
                  />
                </div>
              )}
            </>
          )}
        </main>
      </div>

      <WritePaperDialog
        open={Boolean(writeGap)}
        gap={writeGap}
        paperCount={paperCount}
        onClose={() => setWriteGap(null)}
        onCreated={async (manuscript) => {
          setWriteGap(null)
          setChooserOpen(false)
          const res = await listProjectManuscripts(projectId).catch(() => null)
          if (res) setManuscripts(res.manuscripts || [])
          setSelectedId(manuscript.id)
        }}
      />

      <CreateManuscriptDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreate={async (payload) => {
          const created = await createManuscript(projectId, payload)
          const res = await listProjectManuscripts(projectId)
          setManuscripts(res.manuscripts || [])
          setSelectedId(created.id)
        }}
      />
    </div>
  )
}
