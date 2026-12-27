import { useEffect, useState } from 'react'
import { ArrowLeft, Menu } from 'lucide-react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import ThemeToggle from '../ThemeToggle'
import TokenUsageIndicator from '../TokenUsageIndicator'
import ResearchSubNav from '../ui/ResearchSubNav'
import SectionTabs from '../ui/SectionTabs'
import StepGuide from '../journey/StepGuide'
import { dashboardGuide } from '../../utils/stageGuide'

const EVALUATION_TABS = [
  { key: 'results', label: 'Results', hint: 'Evaluate a run and read its measured metrics.' },
  { key: 'compare', label: 'Compare & statistics', hint: 'Compare models and check whether differences are significant.' },
  { key: 'analysis', label: 'Deeper analysis', hint: 'Ablations, error analysis and robustness.' },
  { key: 'improve', label: 'Improve the model', hint: 'Tuning studies and AI-suggested improvements.' },
  { key: 'report', label: 'Report', hint: 'Generate and export an evaluation report.' },
]
import AblationStudyDashboard from './AblationStudyDashboard'
import ErrorAnalysisDashboard from './ErrorAnalysisDashboard'
import EvaluationConfiguration from './EvaluationConfiguration'
import EvaluationReportViewer from './EvaluationReportViewer'
import EvaluationRunSelector from './EvaluationRunSelector'
import MetricResultsPanel from './MetricResultsPanel'
import ModelComparisonDashboard from './ModelComparisonDashboard'
import OptimizationProposalCard from './OptimizationProposalCard'
import OptimizationStudyDashboard from './OptimizationStudyDashboard'
import RobustnessEvaluationPanel from './RobustnessEvaluationPanel'
import StatisticalAnalysisPanel from './StatisticalAnalysisPanel'
import {
  approveOptimizationProposal,
  approveOptimizationStudy,
  cancelOptimizationStudy,
  compareEvaluations,
  createOptimizationStudy,
  evaluateExperimentRun,
  exportEvaluationReport,
  getEvaluationReport,
  getOptimizationStudy,
  listAblationStudies,
  listOptimizationProposals,
  listRobustnessEvaluations,
  listRunEvaluations,
  rejectOptimizationProposal,
  runErrorAnalysis,
  runStatisticalAnalysis,
  verifyEvaluation,
} from '../../services/evaluationService'
import { listExperimentRuns, listExperiments } from '../../services/experimentService'
import { syncProject } from '../../services/researchWorkspaceService'

export default function EvaluationDashboard() {
  const { projectId } = useParams()
  const { projects = [], openMobileMenu } = useOutletContext() || {}
  const project = projects.find((item) => item.id === projectId)

  const [experiments, setExperiments] = useState([])
  const [selectedExperimentId, setSelectedExperimentId] = useState('')
  const [evaluationTab, setEvaluationTab] = useState('results')
  const [runs, setRuns] = useState([])
  const [selectedRunId, setSelectedRunId] = useState('')
  const [evaluations, setEvaluations] = useState([])
  const [activeEvaluationId, setActiveEvaluationId] = useState('')
  const [verificationResult, setVerificationResult] = useState(null)
  const [comparison, setComparison] = useState(null)
  const [statReport, setStatReport] = useState(null)
  const [ablationStudies, setAblationStudies] = useState([])
  const [errorReport, setErrorReport] = useState(null)
  const [robustnessList, setRobustnessList] = useState([])
  const [optStudy, setOptStudy] = useState(null)
  const [proposals, setProposals] = useState([])
  const [reportRecord, setReportRecord] = useState(null)
  const [exportedText, setExportedText] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [permissionDenied, setPermissionDenied] = useState(false)

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true)
      setError('')
      setPermissionDenied(false)
      try {
        if (project) await syncProject(project)
        const res = await listExperiments(projectId)
        if (!active) return
        const items = res.experiments || []
        setExperiments(items)
        if (items.length) setSelectedExperimentId(items[0].id)
      } catch (err) {
        if (!active) return
        if (err.status === 403 || err.status === 401) setPermissionDenied(true)
        setError(err.message || 'Could not load project evaluation workspace.')
      } finally {
        if (active) setLoading(false)
      }
    }
    if (projectId) load()
    return () => { active = false }
  }, [projectId]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let active = true
    async function loadExpDetails() {
      if (!selectedExperimentId) {
        setRuns([])
        setAblationStudies([])
        return
      }
      const [runsRes, ablRes] = await Promise.all([
        listExperimentRuns(selectedExperimentId).catch(() => ({ runs: [] })),
        listAblationStudies(selectedExperimentId).catch(() => ({ studies: [] })),
      ])
      if (!active) return
      const runItems = runsRes.runs || []
      setRuns(runItems)
      setAblationStudies(ablRes.studies || [])
      const succeeded = runItems.find((r) => r.status === 'succeeded')
      setSelectedRunId(succeeded?.id || '')
    }
    loadExpDetails()
    return () => { active = false }
  }, [selectedExperimentId])

  useEffect(() => {
    let active = true
    async function loadRunEvals() {
      if (!selectedRunId) {
        setEvaluations([])
        setActiveEvaluationId('')
        return
      }
      const res = await listRunEvaluations(selectedRunId).catch(() => ({ evaluations: [] }))
      if (!active) return
      const list = res.evaluations || []
      setEvaluations(list)
      setActiveEvaluationId(list[0]?.id || '')
    }
    loadRunEvals()
    return () => { active = false }
  }, [selectedRunId])

  useEffect(() => {
    let active = true
    async function loadEvalArtifacts() {
      if (!activeEvaluationId) {
        setRobustnessList([])
        setProposals([])
        setReportRecord(null)
        return
      }
      const [rbRes, propRes] = await Promise.all([
        listRobustnessEvaluations(activeEvaluationId).catch(() => ({ robustness_evaluations: [] })),
        listOptimizationProposals(activeEvaluationId).catch(() => ({ proposals: [] })),
      ])
      if (!active) return
      setRobustnessList(rbRes.robustness_evaluations || [])
      setProposals(propRes.proposals || [])
    }
    loadEvalArtifacts()
    return () => { active = false }
  }, [activeEvaluationId])

  const selectedRun = runs.find((r) => r.id === selectedRunId) || null
  const activeEval = evaluations.find((e) => e.id === activeEvaluationId) || evaluations[0] || null

  async function handleRunEvaluation(runId, payload) {
    const created = await evaluateExperimentRun(runId, payload)
    const refreshed = await listRunEvaluations(runId)
    setEvaluations(refreshed.evaluations || [])
    if (created.id) setActiveEvaluationId(created.id)
  }

  return (
    <div className="research-shell ws-shell flex h-full min-h-0 w-full flex-col overflow-hidden">
      <header className="ws-header flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          {openMobileMenu && (
            <button type="button" onClick={openMobileMenu} aria-label="Open navigation menu" className="ws-btn-ghost p-1.5 md:hidden">
              <Menu size={18} />
            </button>
          )}
          <h1 className="truncate text-base font-semibold tracking-tight ws-title sm:text-lg">
            {project?.name || 'Research project'}
          </h1>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <TokenUsageIndicator projectId={projectId} scope="project" />
          <ThemeToggle />
        </div>
        <div className="w-full">
          <ResearchSubNav projectId={projectId} activeKey="development" />
          <Link to={`/projects/${encodeURIComponent(projectId)}/development`} className="ws-btn-ghost mt-2 inline-flex items-center gap-1 px-2 text-xs">
            <ArrowLeft size={13} />Back to step 7 of Plan &amp; build
          </Link>
        </div>
      </header>

      {permissionDenied ? (
        <div className="ws-alert-error m-6 rounded-xl p-6 text-sm">
          Permission denied: you do not have access to evaluation records in this project.
        </div>
      ) : (
        <main className="ws-scrollbar min-h-0 flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          <StepGuide guide={dashboardGuide('evaluations', { evaluations: evaluations.length })} />
          {error && <p className="ws-alert-error rounded-lg px-3 py-2 text-xs">{error}</p>}
          {loading ? (
            <p className="p-4 text-xs text-slate-400">Loading evaluation workspace…</p>
          ) : (
            <>
              <EvaluationRunSelector
                experiments={experiments}
                selectedExperimentId={selectedExperimentId}
                onSelectExperiment={setSelectedExperimentId}
                runs={runs}
                selectedRunId={selectedRunId}
                onSelectRun={setSelectedRunId}
              />

              <SectionTabs tabs={EVALUATION_TABS} active={evaluationTab} onChange={setEvaluationTab} label="Evaluation sections" />

              {evaluationTab === 'results' && (<>
              <EvaluationConfiguration
                selectedRun={selectedRun}
                onRunEvaluation={handleRunEvaluation}
              />

              <MetricResultsPanel
                evaluation={activeEval}
                verificationResult={verificationResult}
                onVerify={async (id) => setVerificationResult(await verifyEvaluation(id))}
              />
              </>)}

              {evaluationTab === 'compare' && (<>
              <ModelComparisonDashboard
                availableEvaluations={evaluations}
                comparison={comparison}
                onCompare={async (payload) => setComparison(await compareEvaluations(payload))}
              />

              <StatisticalAnalysisPanel
                candidateEvaluation={activeEval}
                availableBaselines={evaluations}
                latestReport={statReport}
                onRunStatisticalTest={async (eid, payload) => setStatReport(await runStatisticalAnalysis(eid, payload))}
              />
              </>)}

              {evaluationTab === 'analysis' && (<>
              <AblationStudyDashboard studies={ablationStudies} />

              <ErrorAnalysisDashboard
                evaluation={activeEval}
                report={errorReport}
                onRunErrorAnalysis={async (eid) => setErrorReport(await runErrorAnalysis(eid, {}))}
              />

              <RobustnessEvaluationPanel robustnessEvaluations={robustnessList} />
              </>)}

              {evaluationTab === 'improve' && (<>
              <OptimizationStudyDashboard
                experimentId={selectedExperimentId}
                study={optStudy}
                onCreateStudy={async (expId, payload) => setOptStudy(await createOptimizationStudy(expId, payload))}
                onApproveStudy={async (studyId, payload) => setOptStudy(await approveOptimizationStudy(studyId, payload))}
                onCancelStudy={async (studyId) => setOptStudy(await cancelOptimizationStudy(studyId))}
              />

              <section className="ws-card space-y-2.5 p-4 text-xs">
                <h3 className="text-sm font-semibold ws-title">AI-suggested improvements ({proposals.length})</h3>
                {proposals.length === 0 ? (
                  <p className="ws-muted">No suggestions yet. Evaluate a run first, then the AI can suggest controlled improvements.</p>
                ) : (
                  <div className="space-y-2">
                    {proposals.map((p) => (
                      <OptimizationProposalCard
                        key={p.id}
                        proposal={p}
                        onApprove={async (pid) => {
                          await approveOptimizationProposal(pid)
                          if (activeEval) setProposals((await listOptimizationProposals(activeEval.id)).proposals || [])
                        }}
                        onReject={async (pid) => {
                          await rejectOptimizationProposal(pid)
                          if (activeEval) setProposals((await listOptimizationProposals(activeEval.id)).proposals || [])
                        }}
                      />
                    ))}
                  </div>
                )}
              </section>

              {optStudy && (
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={async () => setOptStudy(await getOptimizationStudy(optStudy.id))}
                    className="ws-btn-secondary !min-h-8 px-3 text-[11px] font-medium"
                  >
                    Refresh tuning study status
                  </button>
                </div>
              )}
              </>)}

              {evaluationTab === 'report' && (
              <EvaluationReportViewer
                evaluationId={activeEval?.id}
                reportRecord={reportRecord}
                exportedContent={exportedText}
                onGenerateReport={async (eid) => setReportRecord(await getEvaluationReport(eid))}
                onExport={async (eid, fmt) => {
                  const res = await exportEvaluationReport(eid, fmt)
                  setExportedText(res.content_text || '')
                }}
              />
              )}
            </>
          )}
        </main>
      )}
    </div>
  )
}
