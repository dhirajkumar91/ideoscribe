import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  FlaskConical,
  Menu,
  RefreshCw,
} from 'lucide-react'
import ThemeToggle from '../ThemeToggle'
import TokenUsageIndicator from '../TokenUsageIndicator'
import ResearchSubNav from '../ui/ResearchSubNav'
import { EmptyState, ErrorState, LoadingState, StatusBadge } from './ui/DevPrimitives'
import WorkspaceStepper from './WorkspaceStepper'
import SnapshotContextDrawer from './SnapshotContextDrawer'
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
  const [copiedKey, setCopiedKey] = useState('')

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

  const handleCopy = (key, val) => {
    if (!val || typeof navigator === 'undefined' || !navigator.clipboard) return
    navigator.clipboard.writeText(val).then(() => {
      setCopiedKey(key)
      window.setTimeout(() => setCopiedKey(''), 1500)
    }).catch(() => {})
  }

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
            <Link
              to={`/projects/${encodeURIComponent(projectId)}`}
              className="ws-btn-ghost !min-h-8 px-2.5 text-xs"
            >
              <ArrowLeft size={13} /> Project Workspace
            </Link>
            <span className="hidden text-xs ws-subtle-text sm:inline">/</span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="truncate text-sm font-semibold tracking-tight ws-title">
                  {snapMeta.title}
                </h1>
                {workspace && (
                  <>
                    <StatusBadge status="verified" />
                    <span className="font-mono text-[11px] ws-muted">
                      {snapMeta.snapshotVersion}
                    </span>
                  </>
                )}
              </div>
              {workspace && (
                <div className="mt-0.5 flex flex-wrap items-center gap-3 text-[11px] ws-subtle-text">
                  <button
                    type="button"
                    onClick={() => handleCopy('snap', snapMeta.snapshotId)}
                    title="Copy Snapshot ID"
                    className="inline-flex items-center gap-1 font-mono hover:text-neutral-200"
                  >
                    Snapshot: {snapMeta.snapshotId ? `${snapMeta.snapshotId.slice(0, 8)}...` : '—'}
                    {copiedKey === 'snap' ? <Check size={10} className="text-emerald-400" /> : <Copy size={10} />}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleCopy('digest', snapMeta.snapshotDigest)}
                    title="Copy SHA-256 Digest"
                    className="hidden items-center gap-1 font-mono sm:inline-flex hover:text-neutral-200"
                  >
                    Digest: {snapMeta.snapshotDigest ? `${snapMeta.snapshotDigest.slice(0, 10)}...` : '—'}
                    {copiedKey === 'digest' ? <Check size={10} className="text-emerald-400" /> : <Copy size={10} />}
                  </button>
                  {snapMeta.approvedAt && (
                    <span className="hidden md:inline">
                      Approved {new Date(snapMeta.approvedAt).toLocaleDateString()}
                    </span>
                  )}
                </div>
              )}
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
                title="Refresh workspace state"
                aria-label="Refresh workspace state"
                className="ws-btn-ghost !min-h-8 !px-2"
              >
                <RefreshCw size={13} className={busyAction ? 'animate-spin' : ''} />
              </button>
            )}
            <ResearchSubNav projectId={projectId} />
            <TokenUsageIndicator projectId={projectId} scope="project" />
            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Main Content Scroll Area */}
      <main
        className="ws-scrollbar flex-1 overflow-y-auto px-4 py-5 sm:px-6"
        style={{ backgroundColor: 'var(--ws-content)' }}
      >
        <div className="mx-auto max-w-7xl space-y-5">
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
            <LoadingState label="Loading immutable verified gap snapshot & development stages..." />
          ) : !workspace ? (
            <EmptyState
              icon={FlaskConical}
              title="No Verified Gap Development Workspace initialized yet"
              description="Verify and approve a research gap inside the Project Workspace first so an immutable snapshot can authorize Hypothesis and Model Development."
              action={
                <Link
                  to={`/projects/${encodeURIComponent(projectId)}`}
                  className="ws-btn-primary inline-flex px-4 py-2 text-xs"
                >
                  Return to Project Workspace
                </Link>
              }
            />
          ) : (
            <>
              {snapMeta.isReopenedOrSuperseded && (
                <div className="ws-alert-warning flex items-start gap-2.5 rounded-lg px-4 py-3 text-xs">
                  <AlertCircle size={15} className="mt-0.5 shrink-0" />
                  <div>
                    <strong>Historical Read-Only Workspace:</strong> {snapMeta.eligibilityMessage}{' '}
                    Existing artifacts bound to Snapshot {snapMeta.snapshotVersion} remain preserved for inspection.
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

              {/* Two-Column Responsive Workspace Composition */}
              <div className="flex flex-col items-start gap-5 xl:flex-row">
                <div className="min-w-0 w-full flex-1">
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
