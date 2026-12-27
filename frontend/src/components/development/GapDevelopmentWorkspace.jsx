import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  FlaskConical,
  Menu,
  RefreshCw,
} from 'lucide-react'
import ThemeToggle from '../ThemeToggle'
import TokenUsageIndicator from '../TokenUsageIndicator'
import ResearchSubNav from '../ui/ResearchSubNav'
import { EmptyState, ErrorState, LoadingState } from './ui/DevPrimitives'
import WorkspaceStepper from './WorkspaceStepper'
import SnapshotContextDrawer from './SnapshotContextDrawer'
import StepGuide from '../journey/StepGuide'
import { developmentStepGuide } from '../../utils/stageGuide'
import Stage1Hypothesis from './stages/Stage1Hypothesis'
import Stage2Solution from './stages/Stage2Solution'
import Stage3Methodology from './stages/Stage3Methodology'
import Stage4Architecture from './stages/Stage4Architecture'
import Stage5ExperimentPlanning from './stages/Stage5ExperimentPlanning'
import Stage6Implementation from './stages/Stage6Implementation'
import Stage7Evaluation from './stages/Stage7Evaluation'
import {
  getDevelopmentWorkspace,
  listProjectDevelopmentWorkspaces,
} from '../../services/gapDevelopmentService'
import {
  extractSnapshotCardMetadata,
  stageAccessMap,
  stageProgressSummary,
} from '../../utils/gapDevelopment'

export default function GapDevelopmentWorkspace() {
  const { projectId, workspaceId } = useParams()
  const navigate = useNavigate()
  const { onOpenSidebar, openMobileMenu } = useOutletContext() || {}
  const handleMenuOpen = openMobileMenu || onOpenSidebar

  const [workspaces, setWorkspaces] = useState([])
  const [workspace, setWorkspace] = useState(null)
  const [activeStage, setActiveStage] = useState('hypothesis')
  const [drawerOpen, setDrawerOpen] = useState(true)
  const [loading, setLoading] = useState(true)
  const [busyAction, setBusyAction] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const loadWorkspaceData = useCallback(async (targetWsId = null) => {
    const listRes = await listProjectDevelopmentWorkspaces(projectId)
    const list = listRes.workspaces || []
    const resolvedId = targetWsId || workspaceId || list[0]?.id || null
    if (!resolvedId) {
      return { list, hydrated: null, resolvedId: null }
    }
    const hydrated = await getDevelopmentWorkspace(resolvedId)
    return { list, hydrated, resolvedId }
  }, [projectId, workspaceId])

  useEffect(() => {
    let cancelled = false
    Promise.resolve()
      .then(() => {
        if (!cancelled) {
          setLoading(true)
          setError('')
        }
        return loadWorkspaceData()
      })
      .then(({ list, hydrated, resolvedId }) => {
        if (cancelled) return
        setWorkspaces(list)
        if (!hydrated) {
          setWorkspace(null)
          return
        }
        if (!workspaceId && resolvedId) {
          navigate(
            `/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(resolvedId)}`,
            { replace: true },
          )
        }
        setWorkspace(hydrated)
        const stageToShow =
          hydrated.current_stage === 'completed'
            ? 'evaluation'
            : hydrated.current_stage || 'hypothesis'
        setActiveStage(stageToShow)
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || 'Could not load development workspace.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [loadWorkspaceData, projectId, workspaceId, navigate])

  const currentWorkspaceId = workspace?.id || null

  const refreshWorkspace = useCallback(async () => {
    if (!currentWorkspaceId) return null
    const fresh = await getDevelopmentWorkspace(currentWorkspaceId)
    setWorkspace(fresh)
    return fresh
  }, [currentWorkspaceId])

  const runAction = useCallback(async (actionKey, fn) => {
    if (busyAction) return null
    setBusyAction(actionKey)
    setError('')
    setNotice('')
    try {
      const result = await fn()
      if (result?.workspace) {
        setWorkspace(result.workspace)
      } else if (currentWorkspaceId) {
        const refreshed = await getDevelopmentWorkspace(currentWorkspaceId)
        setWorkspace(refreshed)
      }
      return result
    } catch (err) {
      setError(err.message || `Failed during ${actionKey}.`)
      return null
    } finally {
      setBusyAction('')
    }
  }, [busyAction, currentWorkspaceId])

  const snapMeta = useMemo(() => extractSnapshotCardMetadata(workspace), [workspace])
  const progress = useMemo(() => stageProgressSummary(workspace), [workspace])
  const accessMap = useMemo(() => stageAccessMap(workspace), [workspace])

  const artifacts = useMemo(() => workspace?.artifacts || {}, [workspace])
  const hypotheses = useMemo(() => artifacts.hypotheses || [], [artifacts])
  const solutions = useMemo(() => artifacts.solution_designs || [], [artifacts])
  const methodologies = useMemo(() => artifacts.methodologies || [], [artifacts])
  const modelDesigns = useMemo(() => artifacts.model_designs || [], [artifacts])
  const datasets = useMemo(() => artifacts.datasets || [], [artifacts])
  const environments = useMemo(() => artifacts.environments || [], [artifacts])
  const codeProjects = useMemo(() => artifacts.code_projects || [], [artifacts])
  const executionJobs = useMemo(() => artifacts.execution_jobs || [], [artifacts])

  // Test-runs finish in the background, so re-check while one is still going.
  const hasActiveRun = executionJobs.some((job) => ['queued', 'preparing', 'running', 'cancelling'].includes(job.status))
  useEffect(() => {
    if (!hasActiveRun || !currentWorkspaceId) return undefined
    const timer = setInterval(() => {
      if (!busyAction) refreshWorkspace().catch(() => {})
    }, 5000)
    return () => clearInterval(timer)
  }, [hasActiveRun, currentWorkspaceId, refreshWorkspace, busyAction])
  const experiments = useMemo(() => artifacts.experiments || [], [artifacts])
  const evaluations = useMemo(() => artifacts.evaluations || [], [artifacts])

  const approvedHypotheses = useMemo(() => hypotheses.filter((h) => h.status === 'approved'), [hypotheses])
  const approvedSolutions = useMemo(() => solutions.filter((s) => s.status === 'approved'), [solutions])
  const approvedModels = useMemo(() => modelDesigns.filter((m) => m.review_status === 'approved'), [modelDesigns])
  const approvedCodeProjects = useMemo(() => codeProjects.filter((c) => c.review_status === 'approved'), [codeProjects])
  const activeMethodology = useMemo(() => {
    if (workspace?.selected_methodology_id) {
      return methodologies.find((m) => m.id === workspace.selected_methodology_id) || methodologies[0] || null
    }
    return methodologies[0] || null
  }, [methodologies, workspace])

  const readOnly = Boolean(snapMeta.isReopenedOrSuperseded)
  const stepGuide = useMemo(() => developmentStepGuide(activeStage, workspace, accessMap), [activeStage, workspace, accessMap])

  return (
    <div
      data-testid="gap-development-workspace"
      className="research-shell ws-shell flex h-full min-h-0 w-full min-w-0 flex-col overflow-hidden"
    >
      {/* Top SaaS Header */}
      <header className="ws-header shrink-0 px-4 py-2.5 sm:px-6">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            {handleMenuOpen && (
              <button
                type="button"
                onClick={handleMenuOpen}
                aria-label="Open navigation sidebar"
                className="ws-btn-ghost !min-h-8 !px-2 lg:hidden"
              >
                <Menu size={16} />
              </button>
            )}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="truncate text-sm font-semibold tracking-tight ws-title">
                  {snapMeta.title}
                </h1>
                {workspace && (
                  <span className="ws-badge px-1.5 py-0.5 text-[10px]" title={`Confirmed gap, version ${snapMeta.snapshotVersion}`}>Confirmed gap</span>
                )}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {workspaces.length > 1 && (
              <select
                aria-label="Select development workspace"
                value={workspace?.id || ''}
                onChange={(e) =>
                  navigate(
                    `/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(e.target.value)}`,
                  )
                }
                className="ws-select !min-h-8 w-44 text-xs"
              >
                {workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.title} ({w.status})
                  </option>
                ))}
              </select>
            )}
            {workspace && (
              <button
                type="button"
                disabled={Boolean(busyAction) || loading}
                onClick={refreshWorkspace}
                title="Refresh"
                aria-label="Refresh workspace state"
                className="ws-btn-ghost !min-h-8 !px-2"
              >
                <RefreshCw size={13} className={busyAction ? 'animate-spin' : ''} />
              </button>
            )}
            <TokenUsageIndicator projectId={projectId} scope="project" />
            <ThemeToggle />
          </div>
          <div className="w-full">
            <ResearchSubNav projectId={projectId} activeKey="development" />
          </div>
        </div>
      </header>

      {/* Main Content Scroll Area */}
      <main
        className="ws-scrollbar flex-1 overflow-y-auto px-4 py-5 sm:px-6"
        style={{ backgroundColor: 'var(--ws-content)' }}
      >
        <div className="@container mx-auto max-w-7xl space-y-5">
          {error && (
            <ErrorState
              title="Action Error"
              message={error}
              onRetry={() => setError('')}
            />
          )}

          {notice && (
            <div
              className="ws-alert-success flex items-center justify-between gap-2 rounded-lg px-4 py-2.5 text-xs"
              role="status"
            >
              <span className="flex items-center gap-2">
                <CheckCircle2 size={14} />
                {notice}
              </span>
              <button
                type="button"
                onClick={() => setNotice('')}
                className="text-xs font-medium underline"
              >
                Dismiss
              </button>
            </div>
          )}

          {loading ? (
            <LoadingState label="Loading your confirmed gap and plan…" />
          ) : !workspace ? (
            <EmptyState
              icon={FlaskConical}
              title="Confirm a research gap first"
              description="Planning and building start from a confirmed gap. Go to “Papers & gaps”, pick a gap, check it and confirm it, then click “Start building on this gap”."
              action={
                <Link
                  to={`/projects/${encodeURIComponent(projectId)}`}
                  className="ws-btn-primary inline-flex px-4 py-2 text-xs"
                >
                  Go to Papers & gaps
                </Link>
              }
            />
          ) : (
            <>
              {snapMeta.isReopenedOrSuperseded && (
                <div className="ws-alert-warning flex items-start gap-2.5 rounded-lg px-4 py-3 text-xs">
                  <AlertCircle size={15} className="mt-0.5 shrink-0" />
                  <div>
                    <strong>Read-only:</strong> {snapMeta.eligibilityMessage}{' '}
                    Your earlier work on this gap version is kept so you can look at it.
                  </div>
                </div>
              )}

              {/* Connected 7-Stage Stepper */}
              <WorkspaceStepper
                workspace={workspace}
                activeStage={activeStage}
                accessMap={accessMap}
                progress={progress}
                onSelectStage={setActiveStage}
              />

              {/* Plain-language guide: what this step is and what to do now */}
              <StepGuide
                guide={stepGuide}
                onNext={() => stepGuide?.next && setActiveStage(stepGuide.next.key)}
                nextAction={stepGuide && !stepGuide.next ? (
                  <Link to={`/projects/${encodeURIComponent(projectId)}/manuscripts`} className="ws-btn-primary inline-flex items-center gap-1.5 px-3.5 py-2 text-xs">
                    Write your paper →
                  </Link>
                ) : null}
              />

              {/* Two-Column Responsive Workspace Composition */}
              <div className="flex flex-col items-start gap-5 @5xl:flex-row">
                <div className="@container min-w-0 w-full flex-1">
                  {activeStage === 'hypothesis' && (
                    <Stage1Hypothesis
                      workspace={workspace}
                      snapMeta={snapMeta}
                      hypotheses={hypotheses}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      onWorkspaceUpdated={setWorkspace}
                      refreshWorkspace={refreshWorkspace}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'solution_design' && (
                    <Stage2Solution
                      workspace={workspace}
                      snapMeta={snapMeta}
                      approvedHypotheses={approvedHypotheses}
                      solutions={solutions}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      onWorkspaceUpdated={setWorkspace}
                      refreshWorkspace={refreshWorkspace}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'methodology' && (
                    <Stage3Methodology
                      workspace={workspace}
                      snapMeta={snapMeta}
                      approvedHypotheses={approvedHypotheses}
                      approvedSolutions={approvedSolutions}
                      methodologies={methodologies}
                      datasets={datasets}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      onWorkspaceUpdated={setWorkspace}
                      refreshWorkspace={refreshWorkspace}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'architecture' && (
                    <Stage4Architecture
                      workspace={workspace}
                      approvedSolutions={approvedSolutions}
                      methodologies={methodologies}
                      modelDesigns={modelDesigns}
                      codeProjects={codeProjects}
                      executionJobs={executionJobs}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'experiment_planning' && (
                    <Stage5ExperimentPlanning
                      projectId={projectId}
                      workspace={workspace}
                      approvedHypotheses={approvedHypotheses}
                      approvedSolutions={approvedSolutions}
                      activeMethodology={activeMethodology}
                      approvedModels={approvedModels}
                      datasets={datasets}
                      environments={environments}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'implementation' && (
                    <Stage6Implementation
                      workspace={workspace}
                      activeMethodology={activeMethodology}
                      approvedModels={approvedModels}
                      codeProjects={codeProjects}
                      executionJobs={executionJobs}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      refreshWorkspace={refreshWorkspace}
                      setNotice={setNotice}
                    />
                  )}

                  {activeStage === 'evaluation' && (
                    <Stage7Evaluation
                      projectId={projectId}
                      workspace={workspace}
                      snapMeta={snapMeta}
                      approvedHypotheses={approvedHypotheses}
                      approvedSolutions={approvedSolutions}
                      activeMethodology={activeMethodology}
                      approvedModels={approvedModels}
                      approvedCodeProjects={approvedCodeProjects}
                      experiments={experiments}
                      evaluations={evaluations}
                      readOnly={readOnly}
                      busyAction={busyAction}
                      runAction={runAction}
                      setNotice={setNotice}
                    />
                  )}
                </div>

                {/* Collapsible Right Supporting Snapshot Inspector */}
                <SnapshotContextDrawer
                  workspace={workspace}
                  snapMeta={snapMeta}
                  open={drawerOpen}
                  onToggle={() => setDrawerOpen((v) => !v)}
                />
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  )
}
