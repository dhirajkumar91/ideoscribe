import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  FlaskConical,
  Layers,
  LoaderCircle,
  Menu,
  Play,
  Plus,
  ShieldCheck,
  Sparkles,
  XCircle,
} from 'lucide-react'
import ThemeToggle from '../ThemeToggle'
import ResearchSubNav from '../ui/ResearchSubNav'
import {
  approveWorkspaceCode,
  createWorkspaceArchitecture,
  createWorkspaceExperiment,
  createWorkspaceHypotheses,
  createWorkspaceMethodology,
  createWorkspaceSolutions,
  evaluateWorkspaceRun,
  generateWorkspaceCode,
  getDevelopmentWorkspace,
  listProjectDevelopmentWorkspaces,
  reviewWorkspaceArchitecture,
  saveWorkspaceExperimentPlan,
  submitWorkspaceExperimentRun,
  transitionDevelopmentStage,
  updateWorkspaceHypothesis,
  updateWorkspaceMethodology,
  updateWorkspaceSolution,
} from '../../services/gapDevelopmentService'
import {
  DEVELOPMENT_STAGES,
  extractSnapshotCardMetadata,
  stageProgressSummary,
  validateProvenanceLinkage,
} from '../../utils/gapDevelopment'

function statusTone(status) {
  switch (status) {
    case 'approved':
    case 'completed':
    case 'succeeded':
    case 'passed':
      return { backgroundColor: 'rgba(34, 197, 94, 0.14)', color: 'var(--ws-success)', border: '1px solid rgba(34, 197, 94, 0.32)' }
    case 'in_progress':
    case 'under_review':
    case 'running':
    case 'queued':
      return { backgroundColor: 'var(--ws-accent-soft)', color: 'var(--ws-accent)', border: '1px solid var(--ws-accent-border)' }
    case 'rejected':
    case 'failed':
      return { backgroundColor: 'rgba(239, 68, 68, 0.14)', color: 'var(--ws-error)', border: '1px solid rgba(239, 68, 68, 0.3)' }
    default:
      return { backgroundColor: 'var(--ws-bg-inset)', color: 'var(--ws-text-muted)', border: '1px solid var(--ws-border-subtle)' }
  }
}

function splitLines(text) {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

function parseJsonSafe(raw, fallback) {
  try {
    return JSON.parse(raw)
  } catch {
    return fallback
  }
}

export default function GapDevelopmentWorkspace() {
  const { projectId, workspaceId } = useParams()
  const navigate = useNavigate()
  const { onOpenSidebar } = useOutletContext() || {}

  const [workspaces, setWorkspaces] = useState([])
  const [workspace, setWorkspace] = useState(null)
  const [activeStage, setActiveStage] = useState('hypothesis')
  const [loading, setLoading] = useState(true)
  const [busyAction, setBusyAction] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [snapshotExpanded, setSnapshotExpanded] = useState(true)

  // Stage 1: Hypothesis form
  const [hypMode, setHypMode] = useState('generate')
  const [hypCount, setHypCount] = useState(2)
  const [hypTitle, setHypTitle] = useState('')
  const [hypProblem, setHypProblem] = useState('')
  const [hypStatement, setHypStatement] = useState('')
  const [hypOutcome, setHypOutcome] = useState('')
  const [hypIndepVar, setHypIndepVar] = useState('')
  const [hypDepVar, setHypDepVar] = useState('')
  const [hypAssumptions, setHypAssumptions] = useState('')
  const [hypCriteria, setHypCriteria] = useState('')

  // Stage 2: Solution Design form
  const [solStrategy, setSolStrategy] = useState('custom_from_scratch')
  const [solJustification, setSolJustification] = useState('')
  const [solTitle, setSolTitle] = useState('')
  const [solApproach, setSolApproach] = useState('')
  const [solReasoning, setSolReasoning] = useState('')
  const [solAdvantages, setSolAdvantages] = useState('')
  const [solLimitations, setSolLimitations] = useState('')
  const [solCompute, setSolCompute] = useState('Single workstation CPU or 1x GPU')

  // Stage 3: Methodology form
  const [methTitle, setMethTitle] = useState('')
  const [methArchDesc, setMethArchDesc] = useState('')
  const [methComponents, setMethComponents] = useState('Custom Feature Extractor\nTask Head')
  const [methPreproc, setMethPreproc] = useState('Normalize inputs')
  const [methSplit, setMethSplit] = useState('Stratified 70% train / 15% validation / 15% test')
  const [methBaselines, setMethBaselines] = useState('')
  const [methProposed, setMethProposed] = useState('')
  const [methTraining, setMethTraining] = useState('')
  const [methHyperparams, setMethHyperparams] = useState('{\n  "learning_rate": 0.001,\n  "batch_size": 32,\n  "epochs": 20\n}')
  const [methMetrics, setMethMetrics] = useState('accuracy\nf1_score')
  const [methAblations, setMethAblations] = useState('Remove custom fusion block')

  // Stage 4: Architecture state
  const [archFramework, setArchFramework] = useState('pytorch')
  const [archStrategies, setArchStrategies] = useState(['custom_from_scratch', 'hybrid_architecture'])
  const [archSolutionId, setArchSolutionId] = useState('')

  // Stage 5: Experiment Planning state
  const [planDatasetId, setPlanDatasetId] = useState('')
  const [planVersionId, setPlanVersionId] = useState('')
  const [planSplitId, setPlanSplitId] = useState('')
  const [planEnvId, setPlanEnvId] = useState('')

  // Stage 7: Experiment & Evaluation state
  const [expName, setExpName] = useState('')
  const [expObjective, setExpObjective] = useState('')
  const [expSeed, setExpSeed] = useState(42)
  const [evalSplitName, setEvalSplitName] = useState('validation')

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
          navigate(`/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(resolvedId)}`, { replace: true })
        }
        setWorkspace(hydrated)
        const stageToShow = hydrated.current_stage === 'completed' ? 'evaluation' : (hydrated.current_stage || 'hypothesis')
        setActiveStage(stageToShow)

        const dsList = hydrated.artifacts?.datasets || []
        const envList = hydrated.artifacts?.environments || []
        if (hydrated.selected_dataset_version_id) {
          setPlanVersionId(hydrated.selected_dataset_version_id)
          const ownerDs = dsList.find((ds) => (ds.versions || []).some((v) => v.id === hydrated.selected_dataset_version_id))
          if (ownerDs) setPlanDatasetId(ownerDs.id)
        } else if (dsList[0]) {
          setPlanDatasetId(dsList[0].id)
          setPlanVersionId(dsList[0].versions?.[0]?.id || '')
        }
        if (hydrated.selected_dataset_split_id) {
          setPlanSplitId(hydrated.selected_dataset_split_id)
        }
        if (hydrated.selected_environment_id) {
          setPlanEnvId(hydrated.selected_environment_id)
        } else if (envList[0]) {
          setPlanEnvId(envList[0].id)
        }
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

  const snapMeta = useMemo(() => extractSnapshotCardMetadata(workspace), [workspace])
  const progress = useMemo(() => stageProgressSummary(workspace), [workspace])
  const artifacts = useMemo(() => workspace?.artifacts || {}, [workspace])
  const hypotheses = useMemo(() => artifacts.hypotheses || [], [artifacts])
  const solutions = useMemo(() => artifacts.solution_designs || [], [artifacts])
  const methodologies = useMemo(() => artifacts.methodologies || [], [artifacts])
  const modelDesigns = useMemo(() => artifacts.model_designs || [], [artifacts])
  const datasets = useMemo(() => artifacts.datasets || [], [artifacts])
  const environments = useMemo(() => artifacts.environments || [], [artifacts])
  const codeProjects = useMemo(() => artifacts.code_projects || [], [artifacts])
  const experiments = useMemo(() => artifacts.experiments || [], [artifacts])
  const evaluations = useMemo(() => artifacts.evaluations || [], [artifacts])

  const approvedHypotheses = useMemo(() => hypotheses.filter((h) => h.status === 'approved'), [hypotheses])
  const approvedSolutions = useMemo(() => solutions.filter((s) => s.status === 'approved'), [solutions])
  const selectedArchSolution = useMemo(() => {
    if (archSolutionId) {
      return approvedSolutions.find((s) => s.id === archSolutionId) || approvedSolutions[0] || null
    }
    const preferred = approvedSolutions.find((s) => archStrategies.includes(s.model_strategy))
    if (workspace?.selected_solution_id) {
      const wsSol = approvedSolutions.find((s) => s.id === workspace.selected_solution_id)
      if (wsSol && archStrategies.includes(wsSol.model_strategy)) return wsSol
    }
    return preferred || approvedSolutions.find((s) => s.id === workspace?.selected_solution_id) || approvedSolutions[0] || null
  }, [approvedSolutions, archSolutionId, archStrategies, workspace])
  const activeMethodology = useMemo(() => {
    if (selectedArchSolution) {
      const bySol = methodologies.find((m) => m.solution_design_id === selectedArchSolution.id)
      if (bySol) return bySol
    }
    if (workspace?.selected_methodology_id) {
      return methodologies.find((m) => m.id === workspace.selected_methodology_id) || methodologies[0] || null
    }
    return methodologies[0] || null
  }, [methodologies, selectedArchSolution, workspace])
  const approvedModels = useMemo(() => modelDesigns.filter((m) => m.review_status === 'approved'), [modelDesigns])
  const activeCodeProject = useMemo(() => {
    if (workspace?.selected_code_project_id) {
      return codeProjects.find((c) => c.id === workspace.selected_code_project_id) || codeProjects[0] || null
    }
    return codeProjects[0] || null
  }, [codeProjects, workspace])

  const selectedDatasetObj = useMemo(
    () => datasets.find((d) => d.id === planDatasetId) || datasets[0] || null,
    [datasets, planDatasetId],
  )
  const selectedDatasetSplits = useMemo(
    () => (selectedDatasetObj?.splits || []).filter((s) => !planVersionId || s.version_id === planVersionId),
    [selectedDatasetObj, planVersionId],
  )

  const readOnly = snapMeta.isReopenedOrSuperseded

  async function runAction(label, fn) {
    setBusyAction(label)
    setError('')
    setNotice('')
    try {
      const res = await fn()
      if (res?.workspace) {
        setWorkspace(res.workspace)
      } else if (res?.id && res?.frozen_snapshot) {
        setWorkspace(res)
      } else if (workspace?.id) {
        const refreshed = await getDevelopmentWorkspace(workspace.id)
        setWorkspace(refreshed)
      }
      return res
    } catch (err) {
      setError(err.message || `Action failed: ${label}`)
      return null
    } finally {
      setBusyAction('')
    }
  }

  async function handleSelectStage(stageKey) {
    setActiveStage(stageKey)
    if (!workspace?.id || readOnly) return
    if (workspace.current_stage !== stageKey) {
      await runAction('switch stage', () => transitionDevelopmentStage(workspace.id, stageKey))
    }
  }

  return (
    <div className="ws-shell flex h-screen flex-col overflow-hidden">
      {/* Header */}
      <header className="ws-header flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          {onOpenSidebar && (
            <button
              type="button"
              onClick={onOpenSidebar}
              className="ws-btn-ghost flex h-8 w-8 items-center justify-center rounded-lg md:hidden"
              aria-label="Open navigation sidebar"
            >
              <Menu size={16} />
            </button>
          )}
          <Link
            to={`/projects/${encodeURIComponent(projectId)}`}
            className="ws-btn-secondary !min-h-8 px-2.5 text-xs"
          >
            <ArrowLeft size={13} />
            Project Workspace
          </Link>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-sm font-semibold ws-title">
                Verified Gap Development Workspace
              </h1>
              {workspace && (
                <span className="ws-badge px-2 py-0.5 text-[10px] font-medium" style={statusTone('completed')}>
                  Verified
                </span>
              )}
            </div>
            <p className="text-[11px] ws-muted">
              Immutable snapshot-backed hypothesis, methodology, custom architecture, code &amp; experiment pipeline
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {workspaces.length > 1 && (
            <select
              value={workspace?.id || ''}
              onChange={(e) => {
                const nextId = e.target.value
                if (nextId) navigate(`/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(nextId)}`)
              }}
              className="ws-select !min-h-8 max-w-xs text-xs"
              aria-label="Select development workspace"
            >
              {workspaces.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title} ({item.current_stage})
                </option>
              ))}
            </select>
          )}
          <ResearchSubNav projectId={projectId} activeKey="development" includeWorkspace />
          <ThemeToggle />
        </div>
      </header>

      <main className="ws-scrollbar min-h-0 flex-1 overflow-y-auto p-4 md:p-6">
        <div className="mx-auto max-w-7xl space-y-5">
          {error && (
            <div className="ws-alert-error flex items-start gap-2.5 text-xs">
              <AlertCircle size={15} className="mt-0.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {notice && (
            <div className="ws-card-inset flex items-start gap-2.5 border p-3 text-xs ws-title" style={{ borderColor: 'rgba(34, 197, 94, 0.35)' }}>
              <CheckCircle2 size={15} className="mt-0.5 shrink-0" style={{ color: 'var(--ws-success)' }} />
              <span>{notice}</span>
            </div>
          )}

          {loading ? (
            <div className="ws-card flex items-center justify-center gap-2 p-10 text-xs ws-muted">
              <LoaderCircle size={16} className="animate-spin" />
              Loading verified research development workspace...
            </div>
          ) : !workspace ? (
            <div className="ws-card space-y-3 p-8 text-center">
              <ShieldCheck size={28} className="mx-auto" style={{ color: 'var(--ws-accent)' }} />
              <h2 className="text-base font-semibold ws-title">No Verified Gap Selected for Development</h2>
              <p className="mx-auto max-w-lg text-xs leading-5 ws-muted">
                Only verified research gaps with an approved immutable snapshot can enter hypothesis and model development.
                Open the Gap Dashboard in your Project Workspace, verify a gap, approve it as Verified, and click
                <span className="font-semibold ws-title"> Proceed to Research Development</span>.
              </p>
              <Link to={`/projects/${encodeURIComponent(projectId)}`} className="ws-btn-primary inline-flex px-4 py-2 text-xs">
                <ArrowLeft size={13} />
                Return to Gap Dashboard
              </Link>
            </div>
          ) : (
            <>
              {readOnly && (
                <div className="ws-card-inset flex items-start gap-2.5 p-3.5 text-xs" style={{ borderColor: 'rgba(245, 158, 11, 0.45)', backgroundColor: 'rgba(245, 158, 11, 0.08)' }}>
                  <AlertCircle size={15} className="mt-0.5 shrink-0" style={{ color: 'var(--ws-warning)' }} />
                  <div>
                    <p className="font-semibold ws-title">Historical Snapshot Workspace (Read-Only)</p>
                    <p className="mt-0.5 ws-muted">{snapMeta.eligibilityMessage}</p>
                  </div>
                </div>
              )}

              {/* Immutable Verified Gap Snapshot Summary Card */}
              <section className="ws-card overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b ws-border-subtle px-4 py-3">
                  <button
                    type="button"
                    onClick={() => setSnapshotExpanded((prev) => !prev)}
                    className="flex min-w-0 items-center gap-2 text-left"
                  >
                    {snapshotExpanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                    <span className="truncate text-sm font-semibold ws-title">{snapMeta.title}</span>
                    <span className="ws-badge px-2 py-0.5 text-[10px] font-semibold" style={statusTone('completed')}>
                      {snapMeta.statusBadge}
                    </span>
                    <span className="ws-badge-accent px-2 py-0.5 text-[10px]">{snapMeta.snapshotVersion}</span>
                  </button>

                  <div className="flex flex-wrap items-center gap-3 text-[11px] ws-muted">
                    <span>Snapshot ID: <code className="ws-title">{snapMeta.snapshotId.slice(0, 12)}</code></span>
                    <span>Digest: <code className="ws-title">{snapMeta.snapshotDigest.slice(0, 12)}</code></span>
                    <span>Approved by: <strong className="ws-title">{snapMeta.approvedBy}</strong></span>
                    {snapMeta.approvedAt && (
                      <span>Approved: <strong className="ws-title">{new Date(snapMeta.approvedAt).toLocaleString()}</strong></span>
                    )}
                  </div>
                </div>

                {snapshotExpanded && (
                  <div className="grid gap-4 p-4 lg:grid-cols-3">
                    <div className="space-y-3 lg:col-span-2">
                      <div>
                        <p className="ws-label">Immutable Snapshot Description</p>
                        <p className="mt-1 text-xs leading-5 ws-title">{snapMeta.description}</p>
                      </div>
                      {snapMeta.researchQuestion && (
                        <div>
                          <p className="ws-label">Research Question</p>
                          <p className="mt-1 text-xs leading-5 ws-muted">{snapMeta.researchQuestion}</p>
                        </div>
                      )}
                      {snapMeta.whyItMatters && (
                        <div>
                          <p className="ws-label">Research Significance</p>
                          <p className="mt-1 text-xs leading-5 ws-muted">{snapMeta.whyItMatters}</p>
                        </div>
                      )}
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="ws-card-inset p-3">
                          <p className="ws-label">Supporting Evidence ({snapMeta.supportingEvidence.length})</p>
                          <ul className="mt-1.5 space-y-1 text-[11px] ws-muted">
                            {snapMeta.supportingEvidence.length === 0 ? (
                              <li>No supporting items recorded in snapshot.</li>
                            ) : (
                              snapMeta.supportingEvidence.slice(0, 5).map((ev, i) => (
                                <li key={i} className="truncate">• {typeof ev === 'string' ? ev : ev.source_title || ev.observation || ev.explanation}</li>
                              ))
                            )}
                          </ul>
                        </div>
                        <div className="ws-card-inset p-3">
                          <p className="ws-label">Contradicting Evidence ({snapMeta.contradictingEvidence.length})</p>
                          <ul className="mt-1.5 space-y-1 text-[11px] ws-muted">
                            {snapMeta.contradictingEvidence.length === 0 ? (
                              <li>No contradicting evidence recorded.</li>
                            ) : (
                              snapMeta.contradictingEvidence.slice(0, 5).map((ev, i) => (
                                <li key={i} className="truncate">• {typeof ev === 'string' ? ev : ev.source_title || ev.explanation}</li>
                              ))
                            )}
                          </ul>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-3">
                      <div className="ws-card-inset p-3">
                        <p className="ws-label">Related Papers ({snapMeta.relatedPapers.length})</p>
                        <ul className="mt-1.5 space-y-1 text-[11px] ws-title">
                          {snapMeta.relatedPapers.length === 0 ? (
                            <li className="ws-muted">None specified.</li>
                          ) : (
                            snapMeta.relatedPapers.slice(0, 6).map((p, idx) => <li key={idx} className="truncate">{p}</li>)
                          )}
                        </ul>
                      </div>
                      <div className="ws-card-inset p-3">
                        <p className="ws-label">Identified Limitations ({snapMeta.knownLimitations.length})</p>
                        <ul className="mt-1.5 space-y-1 text-[11px] ws-muted">
                          {snapMeta.knownLimitations.length === 0 ? (
                            <li>No limitations flagged in snapshot.</li>
                          ) : (
                            snapMeta.knownLimitations.slice(0, 4).map((lim, idx) => <li key={idx}>• {lim}</li>)
                          )}
                        </ul>
                      </div>
                      <div className="ws-card-inset p-3">
                        <p className="ws-label">Verification Reports ({snapMeta.verificationReports.length})</p>
                        {snapMeta.verificationReports.slice(0, 2).map((vr) => (
                          <div key={vr.id} className="mt-1.5 text-[11px] ws-muted">
                            <span className="font-semibold ws-title">{vr.verification_status}</span> · {vr.novelty_verdict}
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </section>

              {/* Progress Bar & 7-Stage Stepper */}
              <section className="ws-card p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="ws-label">Development Progress (Independent of Verified Gap Status)</p>
                    <p className="mt-0.5 text-xs ws-title">
                      {progress.completedCount} of {progress.totalCount} stages completed ({progress.percent}%)
                    </p>
                  </div>
                  <div className="h-2 w-48 overflow-hidden rounded-full" style={{ backgroundColor: 'var(--ws-bg-inset)' }}>
                    <div
                      className="h-full transition-all"
                      style={{ width: `${progress.percent}%`, backgroundColor: 'var(--ws-accent)' }}
                    />
                  </div>
                </div>

                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-7">
                  {DEVELOPMENT_STAGES.map((stage) => {
                    const st = workspace.stage_statuses?.[stage.key] || 'not_started'
                    const isSelected = activeStage === stage.key
                    return (
                      <button
                        key={stage.key}
                        type="button"
                        onClick={() => handleSelectStage(stage.key)}
                        className="rounded-lg border p-2.5 text-left transition"
                        style={{
                          borderColor: isSelected ? 'var(--ws-accent)' : 'var(--ws-border-subtle)',
                          backgroundColor: isSelected ? 'var(--ws-accent-soft)' : 'var(--ws-bg-elevated)',
                        }}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[10px] font-semibold ws-subtle-text">Stage {stage.order}</span>
                          <span className="rounded px-1.5 py-0.5 text-[9px] font-medium" style={statusTone(st)}>
                            {st.replace('_', ' ')}
                          </span>
                        </div>
                        <p className="mt-1 truncate text-xs font-semibold ws-title">{stage.shortLabel}</p>
                      </button>
                    )
                  })}
                </div>
              </section>

              {/* Active Stage Content */}
              {activeStage === 'hypothesis' && (
                <section className="ws-card space-y-4 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-base font-semibold ws-title">Stage 1 — Hypothesis Generation &amp; Approval</h2>
                      <p className="text-xs ws-muted">
                        AI proposals require explicit researcher review before solution design. All hypotheses retain immutable snapshot provenance.
                      </p>
                    </div>
                    <div className="flex gap-2">
                      <button type="button" onClick={() => setHypMode('generate')} className={hypMode === 'generate' ? 'ws-btn-primary px-3 py-1.5 text-xs' : 'ws-btn-secondary px-3 py-1.5 text-xs'}>
                        <Sparkles size={13} /> Generate with AI
                      </button>
                      <button type="button" onClick={() => setHypMode('manual')} className={hypMode === 'manual' ? 'ws-btn-primary px-3 py-1.5 text-xs' : 'ws-btn-secondary px-3 py-1.5 text-xs'}>
                        <Plus size={13} /> Create Manually
                      </button>
                    </div>
                  </div>

                  {!readOnly && hypMode === 'generate' && (
                    <div className="ws-card-inset flex flex-wrap items-end gap-3 p-3.5">
                      <label className="space-y-1">
                        <span className="ws-label">Number of Hypotheses</span>
                        <input type="number" min={1} max={5} value={hypCount} onChange={(e) => setHypCount(Number(e.target.value) || 2)} className="ws-input w-24 text-xs" />
                      </label>
                      <button
                        type="button"
                        disabled={Boolean(busyAction)}
                        onClick={() => {
                          const reqKey =
                            typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
                              ? crypto.randomUUID()
                              : `hyp-${Date.now()}`
                          runAction('generate hypotheses', () =>
                            createWorkspaceHypotheses(workspace.id, {
                              mode: 'generate',
                              count: hypCount,
                              idempotency_key: reqKey,
                            }),
                          ).then((res) => {
                            if (res?.hypotheses?.length) {
                              setNotice(
                                `Generated ${res.hypotheses.length} candidate hypothesis proposal(s) from immutable snapshot v${snapMeta.snapshotVersion.replace(/^v/, '')}. Review and approve one to continue.`,
                              )
                            }
                          })
                        }}
                        className="ws-btn-primary px-4 py-2 text-xs"
                      >
                        {busyAction === 'generate hypotheses' ? <LoaderCircle size={13} className="animate-spin" /> : <Sparkles size={13} />}
                        Generate Candidate Hypotheses
                      </button>
                    </div>
                  )}

                  {!readOnly && hypMode === 'manual' && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault()
                        const vars = []
                        if (hypIndepVar.trim()) vars.push({ name: hypIndepVar.trim(), role: 'independent' })
                        if (hypDepVar.trim()) vars.push({ name: hypDepVar.trim(), role: 'dependent' })
                        runAction('create hypothesis', () =>
                          createWorkspaceHypotheses(workspace.id, {
                            mode: 'manual',
                            title: hypTitle.trim(),
                            problem_statement: hypProblem.trim(),
                            hypothesis_statement: hypStatement.trim(),
                            expected_outcome: hypOutcome.trim(),
                            measurable_variables: vars,
                            assumptions: splitLines(hypAssumptions),
                            validation_criteria: splitLines(hypCriteria),
                          }),
                        ).then((res) => {
                          if (res) {
                            setHypTitle(''); setHypProblem(''); setHypStatement(''); setHypOutcome('')
                            setHypIndepVar(''); setHypDepVar(''); setHypAssumptions(''); setHypCriteria('')
                            setNotice('Created testable hypothesis linked to immutable gap snapshot.')
                          }
                        })
                      }}
                      className="ws-card-inset grid gap-3 p-4 md:grid-cols-2"
                    >
                      <label className="space-y-1 md:col-span-2">
                        <span className="ws-label">Hypothesis Title *</span>
                        <input required value={hypTitle} onChange={(e) => setHypTitle(e.target.value)} className="ws-input text-xs" placeholder="e.g., Speaker-adaptive scattering improves dysarthric ASR WER" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Problem Statement *</span>
                        <textarea required rows={2} value={hypProblem} onChange={(e) => setHypProblem(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Falsifiable Hypothesis Statement *</span>
                        <textarea required rows={2} value={hypStatement} onChange={(e) => setHypStatement(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Expected Outcome *</span>
                        <textarea required rows={2} value={hypOutcome} onChange={(e) => setHypOutcome(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Validation Criteria / Falsification Tests (one per line) *</span>
                        <textarea required rows={2} value={hypCriteria} onChange={(e) => setHypCriteria(e.target.value)} className="ws-textarea text-xs" placeholder="Statistically significant WER drop (p < 0.05)" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Independent Variable</span>
                        <input value={hypIndepVar} onChange={(e) => setHypIndepVar(e.target.value)} className="ws-input text-xs" placeholder="Feature representation architecture" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Dependent Variable</span>
                        <input value={hypDepVar} onChange={(e) => setHypDepVar(e.target.value)} className="ws-input text-xs" placeholder="Word Error Rate (WER)" />
                      </label>
                      <label className="space-y-1 md:col-span-2">
                        <span className="ws-label">Assumptions &amp; Limitations (one per line)</span>
                        <textarea rows={2} value={hypAssumptions} onChange={(e) => setHypAssumptions(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <div className="md:col-span-2 flex justify-end">
                        <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-2 text-xs">
                          <Plus size={13} /> Save Hypothesis Proposal
                        </button>
                      </div>
                    </form>
                  )}

                  {/* Hypothesis List / Comparison */}
                  <div className="grid gap-3 md:grid-cols-2">
                    {hypotheses.length === 0 ? (
                      <p className="text-xs ws-muted">No hypotheses created yet. Generate proposals or create one manually above.</p>
                    ) : (
                      hypotheses.map((h) => (
                        <article key={h.id} className="ws-card-inset flex flex-col justify-between gap-3 p-4">
                          <div className="space-y-2">
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <h3 className="text-sm font-semibold ws-title">{h.title}</h3>
                              <span className="rounded px-2 py-0.5 text-[10px] font-semibold" style={statusTone(h.status)}>
                                {h.status}
                              </span>
                            </div>
                            <p className="text-xs ws-muted">{h.hypothesis_statement}</p>
                            <p className="text-[11px] ws-title"><strong>Expected Outcome:</strong> {h.expected_outcome}</p>
                            {validateProvenanceLinkage(h, workspace) && (
                              <p className="text-[10px] ws-subtle-text">Provenance: snapshot {workspace.finalized_snapshot_id.slice(0, 8)}</p>
                            )}
                          </div>
                          {!readOnly && (
                            <div className="flex flex-wrap gap-2 border-t ws-border-subtle pt-2.5">
                              {h.status !== 'approved' && (
                                <button
                                  type="button"
                                  disabled={Boolean(busyAction)}
                                  onClick={() => runAction('approve hypothesis', () => updateWorkspaceHypothesis(workspace.id, h.id, { status: 'approved' }))}
                                  className="ws-btn-primary !min-h-7 px-2.5 text-[11px]"
                                >
                                  <Check size={12} /> Approve Hypothesis
                                </button>
                              )}
                              {h.status !== 'rejected' && (
                                <button
                                  type="button"
                                  disabled={Boolean(busyAction)}
                                  onClick={() => runAction('reject hypothesis', () => updateWorkspaceHypothesis(workspace.id, h.id, { status: 'rejected' }))}
                                  className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]"
                                >
                                  <XCircle size={12} /> Reject
                                </button>
                              )}
                            </div>
                          )}
                        </article>
                      ))
                    )}
                  </div>
                </section>
              )}

              {activeStage === 'solution_design' && (
                <section className="ws-card space-y-4 p-5">
                  <div>
                    <h2 className="text-base font-semibold ws-title">Stage 2 — Solution Design</h2>
                    <p className="text-xs ws-muted">
                      Supports Custom Architecture from Scratch, Hybrid Architecture, and Pretrained Adaptation (requires explicit justification).
                    </p>
                  </div>

                  {approvedHypotheses.length === 0 ? (
                    <div className="ws-card-inset p-4 text-xs ws-muted">
                      Approve at least one hypothesis in Stage 1 before creating solution designs.
                    </div>
                  ) : !readOnly && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault()
                        const hypId = workspace.selected_hypothesis_id || approvedHypotheses[0].id
                        runAction('create solution', () =>
                          createWorkspaceSolutions(workspace.id, {
                            mode: 'manual',
                            hypothesis_id: hypId,
                            title: solTitle.trim(),
                            model_strategy: solStrategy,
                            pretrained_justification: solJustification.trim(),
                            research_problem: approvedHypotheses[0].problem_statement,
                            proposed_approach: solApproach.trim(),
                            technical_reasoning: solReasoning.trim(),
                            expected_advantages: splitLines(solAdvantages),
                            limitations: splitLines(solLimitations),
                            computational_requirements: { summary: solCompute },
                          }),
                        ).then((res) => {
                          if (res) {
                            setSolTitle(''); setSolApproach(''); setSolReasoning(''); setSolAdvantages(''); setSolLimitations('')
                            setNotice('Created solution design candidate.')
                          }
                        })
                      }}
                      className="ws-card-inset grid gap-3 p-4 md:grid-cols-2"
                    >
                      <label className="space-y-1">
                        <span className="ws-label">Solution Strategy *</span>
                        <select value={solStrategy} onChange={(e) => setSolStrategy(e.target.value)} className="ws-select text-xs">
                          <option value="custom_from_scratch">Custom Architecture from Scratch</option>
                          <option value="hybrid_architecture">Hybrid Architecture</option>
                          <option value="pretrained_adaptation">Pretrained Model Adaptation (Justification Required)</option>
                        </select>
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Solution Title *</span>
                        <input required value={solTitle} onChange={(e) => setSolTitle(e.target.value)} className="ws-input text-xs" placeholder="e.g., Custom Scattering-Conformer Dual Encoder" />
                      </label>
                      {solStrategy === 'pretrained_adaptation' && (
                        <label className="space-y-1 md:col-span-2">
                          <span className="ws-label">Explicit Pretrained Adaptation Justification *</span>
                          <textarea required rows={2} value={solJustification} onChange={(e) => setSolJustification(e.target.value)} className="ws-textarea text-xs" placeholder="Explain why custom or hybrid from-scratch designs cannot address this gap..." />
                        </label>
                      )}
                      <label className="space-y-1">
                        <span className="ws-label">Proposed Technical Approach *</span>
                        <textarea required rows={2} value={solApproach} onChange={(e) => setSolApproach(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Technical Reasoning &amp; Baselines *</span>
                        <textarea required rows={2} value={solReasoning} onChange={(e) => setSolReasoning(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Expected Advantages (one per line)</span>
                        <textarea rows={2} value={solAdvantages} onChange={(e) => setSolAdvantages(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Limitations &amp; Risks (one per line)</span>
                        <textarea rows={2} value={solLimitations} onChange={(e) => setSolLimitations(e.target.value)} className="ws-textarea text-xs" />
                      </label>
                      <label className="space-y-1 md:col-span-2">
                        <span className="ws-label">Expected Computational Requirements</span>
                        <input value={solCompute} onChange={(e) => setSolCompute(e.target.value)} className="ws-input text-xs" />
                      </label>
                      <div className="md:col-span-2 flex flex-wrap justify-between gap-2">
                        <button
                          type="button"
                          disabled={Boolean(busyAction)}
                          onClick={() => runAction('generate solutions', () => createWorkspaceSolutions(workspace.id, { mode: 'generate', hypothesis_id: workspace.selected_hypothesis_id || approvedHypotheses[0].id }))}
                          className="ws-btn-secondary px-3 py-2 text-xs"
                        >
                          <Sparkles size={13} /> Generate AI Candidates
                        </button>
                        <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-2 text-xs">
                          <Plus size={13} /> Save Solution Proposal
                        </button>
                      </div>
                    </form>
                  )}

                  <div className="grid gap-3 md:grid-cols-2">
                    {solutions.map((s) => (
                      <article key={s.id} className="ws-card-inset flex flex-col justify-between gap-3 p-4">
                        <div className="space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h3 className="text-sm font-semibold ws-title">{s.title}</h3>
                            <span className="ws-badge-accent px-2 py-0.5 text-[10px]">{s.model_strategy}</span>
                          </div>
                          <span className="inline-block rounded px-2 py-0.5 text-[10px] font-semibold" style={statusTone(s.status)}>{s.status}</span>
                          <p className="text-xs ws-muted">{s.proposed_approach}</p>
                        </div>
                        {!readOnly && (
                          <div className="flex gap-2 border-t ws-border-subtle pt-2.5">
                            {s.status !== 'approved' && (
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() => runAction('approve solution', () => updateWorkspaceSolution(workspace.id, s.id, { status: 'approved' }))}
                                className="ws-btn-primary !min-h-7 px-2.5 text-[11px]"
                              >
                                <Check size={12} /> Approve Solution
                              </button>
                            )}
                            {s.status !== 'rejected' && (
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() => runAction('reject solution', () => updateWorkspaceSolution(workspace.id, s.id, { status: 'rejected' }))}
                                className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]"
                              >
                                Reject
                              </button>
                            )}
                          </div>
                        )}
                      </article>
                    ))}
                  </div>
                </section>
              )}

              {activeStage === 'methodology' && (
                <section className="ws-card space-y-4 p-5">
                  <h2 className="text-base font-semibold ws-title">Stage 3 — Versioned Methodology Design</h2>
                  {approvedSolutions.length === 0 ? (
                    <p className="text-xs ws-muted">Approve a solution design in Stage 2 before building a methodology.</p>
                  ) : (
                    <>
                      {!readOnly && (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault()
                            const solId = workspace.selected_solution_id || approvedSolutions[0].id
                            const payload = {
                              mode: 'manual',
                              solution_design_id: solId,
                              title: methTitle.trim() || `Methodology for ${approvedSolutions[0].title}`,
                              architecture_description: methArchDesc.trim(),
                              component_descriptions: splitLines(methComponents),
                              data_preprocessing: splitLines(methPreproc),
                              dataset_split_strategy: methSplit.trim(),
                              baseline_methods: splitLines(methBaselines),
                              proposed_method: methProposed.trim(),
                              training_strategy: methTraining.trim(),
                              hyperparameters: parseJsonSafe(methHyperparams, {}),
                              evaluation_metrics: splitLines(methMetrics),
                              ablation_studies: splitLines(methAblations),
                              approve: true,
                            }
                            runAction('save methodology', () => createWorkspaceMethodology(workspace.id, payload))
                          }}
                          className="ws-card-inset grid gap-3 p-4 md:grid-cols-2"
                        >
                          <label className="space-y-1">
                            <span className="ws-label">Methodology Title *</span>
                            <input required value={methTitle} onChange={(e) => setMethTitle(e.target.value)} className="ws-input text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Dataset Split Strategy *</span>
                            <input required value={methSplit} onChange={(e) => setMethSplit(e.target.value)} className="ws-input text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Architecture Overview *</span>
                            <textarea required rows={2} value={methArchDesc} onChange={(e) => setMethArchDesc(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Proposed Method *</span>
                            <textarea required rows={2} value={methProposed} onChange={(e) => setMethProposed(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Training Strategy *</span>
                            <textarea required rows={2} value={methTraining} onChange={(e) => setMethTraining(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Hyperparameters JSON</span>
                            <textarea rows={2} value={methHyperparams} onChange={(e) => setMethHyperparams(e.target.value)} className="ws-textarea font-mono text-[11px]" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Component Descriptions (one per line)</span>
                            <textarea rows={2} value={methComponents} onChange={(e) => setMethComponents(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Preprocessing Steps (one per line)</span>
                            <textarea rows={2} value={methPreproc} onChange={(e) => setMethPreproc(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Baselines (one per line) *</span>
                            <textarea required rows={2} value={methBaselines} onChange={(e) => setMethBaselines(e.target.value)} className="ws-textarea text-xs" placeholder="Conformer-CTC Baseline" />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Evaluation Metrics (one per line) *</span>
                            <textarea required rows={2} value={methMetrics} onChange={(e) => setMethMetrics(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <label className="space-y-1 md:col-span-2">
                            <span className="ws-label">Ablation Studies (one per line)</span>
                            <textarea rows={2} value={methAblations} onChange={(e) => setMethAblations(e.target.value)} className="ws-textarea text-xs" />
                          </label>
                          <div className="md:col-span-2 flex flex-wrap justify-between gap-2">
                            <button
                              type="button"
                              disabled={Boolean(busyAction)}
                              onClick={() => runAction('generate methodology', () => createWorkspaceMethodology(workspace.id, { mode: 'generate', solution_design_id: workspace.selected_solution_id || approvedSolutions[0].id }))}
                              className="ws-btn-secondary px-3 py-2 text-xs"
                            >
                              <Sparkles size={13} /> Generate Methodology
                            </button>
                            <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-2 text-xs">
                              <Check size={13} /> Save &amp; Approve Methodology
                            </button>
                          </div>
                        </form>
                      )}

                      {activeMethodology && (
                        <div className="ws-card-inset space-y-2 p-4">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h3 className="text-sm font-semibold ws-title">{activeMethodology.title} (v{activeMethodology.version})</h3>
                            {!readOnly && (
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() => runAction('approve methodology', () => updateWorkspaceMethodology(workspace.id, activeMethodology.id, { approve: true }))}
                                className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                              >
                                <Check size={12} /> Approve Methodology for Architecture
                              </button>
                            )}
                          </div>
                          <p className="text-xs ws-muted">{activeMethodology.proposed_method}</p>
                        </div>
                      )}
                    </>
                  )}
                </section>
              )}

              {activeStage === 'architecture' && (
                <section className="ws-card space-y-4 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-base font-semibold ws-title">Stage 4 — Model Architecture Design</h2>
                      <p className="text-xs ws-muted">Generate custom, hybrid, or justified pretrained architectures aligned with your methodology.</p>
                    </div>
                  </div>

                  {!approvedSolutions.length || !activeMethodology ? (
                    <p className="text-xs ws-muted">Complete and approve Stage 2 Solution Design and Stage 3 Methodology first.</p>
                  ) : (
                    <>
                      {!readOnly && (
                        <div className="ws-card-inset flex flex-wrap items-end gap-3 p-3.5">
                          <label className="space-y-1">
                            <span className="ws-label">Approved Solution Design</span>
                            <select
                              value={selectedArchSolution?.id || ''}
                              onChange={(e) => setArchSolutionId(e.target.value)}
                              className="ws-select max-w-xs text-xs"
                            >
                              {approvedSolutions.map((sol) => (
                                <option key={sol.id} value={sol.id}>
                                  {sol.title} ({sol.model_strategy})
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Framework</span>
                            <select value={archFramework} onChange={(e) => setArchFramework(e.target.value)} className="ws-select text-xs">
                              <option value="pytorch">PyTorch</option>
                              <option value="tensorflow">TensorFlow</option>
                              <option value="jax">JAX</option>
                            </select>
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label">Strategies</span>
                            <select
                              value={archStrategies.join(',')}
                              onChange={(e) => setArchStrategies(e.target.value.split(','))}
                              className="ws-select text-xs"
                            >
                              <option value="custom_from_scratch,hybrid_architecture">Custom + Hybrid (Recommended)</option>
                              <option value="custom_from_scratch">Custom From Scratch Only</option>
                              <option value="hybrid_architecture">Hybrid Architecture Only</option>
                            </select>
                          </label>
                          <button
                            type="button"
                            disabled={Boolean(busyAction)}
                            onClick={() =>
                              runAction('generate architectures', () =>
                                createWorkspaceArchitecture(workspace.id, {
                                  mode: 'generate',
                                  solution_id: selectedArchSolution?.id || workspace.selected_solution_id || approvedSolutions[0].id,
                                  methodology_id: activeMethodology.id,
                                  framework: archFramework,
                                  strategies: archStrategies,
                                  count: 2,
                                }),
                              ).then((res) => {
                                if (res?.model_designs?.length) {
                                  setNotice(`Generated ${res.model_designs.length} validated candidate architecture(s). Review and approve one to proceed.`)
                                }
                              })
                            }
                            className="ws-btn-primary px-4 py-2 text-xs"
                          >
                            {busyAction === 'generate architectures' ? <LoaderCircle size={13} className="animate-spin" /> : <Layers size={13} />}
                            Generate Candidate Architectures
                          </button>
                        </div>
                      )}

                      <div className="grid gap-3 md:grid-cols-2">
                        {modelDesigns.map((m) => (
                          <article key={m.id} className="ws-card-inset space-y-2 p-4">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <h3 className="text-sm font-semibold ws-title">{m.model_name || m.name}</h3>
                              <span className="rounded px-2 py-0.5 text-[10px] font-semibold" style={statusTone(m.review_status)}>
                                {m.review_status}
                              </span>
                            </div>
                            <p className="text-[11px] ws-muted">
                              {m.framework} · {m.strategy || m.model_strategy} · {m.architecture_spec?.architecture_type || m.architecture_type || 'custom'} · {(m.architecture_spec?.components || []).length} components
                            </p>
                            {!readOnly && m.review_status !== 'approved' && (
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() => runAction('approve architecture', () => reviewWorkspaceArchitecture(workspace.id, m.id, { status: 'approved' }))}
                                className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                              >
                                <Check size={12} /> Approve Architecture
                              </button>
                            )}
                          </article>
                        ))}
                      </div>
                    </>
                  )}
                </section>
              )}

              {activeStage === 'experiment_planning' && (
                <section className="ws-card space-y-4 p-5">
                  <h2 className="text-base font-semibold ws-title">Stage 5 — Experiment Planning (Dataset, Split &amp; Environment)</h2>
                  <p className="text-xs ws-muted">Bind an immutable Dataset Version, leakage-checked Dataset Split, and validated Research Environment.</p>

                  {datasets.length === 0 || environments.length === 0 ? (
                    <div className="ws-card-inset space-y-2 p-4 text-xs ws-muted">
                      <p>
                        {datasets.length === 0 ? 'No project dataset uploaded yet. ' : ''}
                        {environments.length === 0 ? 'No active research environment detected yet. ' : ''}
                        Create them in the Experiments Workspace or via API before locking your plan.
                      </p>
                      <Link to={`/projects/${encodeURIComponent(projectId)}/experiments`} className="ws-btn-secondary inline-flex px-3 py-1.5 text-xs">
                        Open Experiments &amp; Environment Manager
                      </Link>
                    </div>
                  ) : (
                    <div className="ws-card-inset grid gap-3 p-4 md:grid-cols-3">
                      <label className="space-y-1">
                        <span className="ws-label">Dataset &amp; Version</span>
                        <select
                          value={planVersionId}
                          onChange={(e) => {
                            const vid = e.target.value
                            setPlanVersionId(vid)
                            const ownerDs = datasets.find((d) => (d.versions || []).some((v) => v.id === vid))
                            if (ownerDs) setPlanDatasetId(ownerDs.id)
                          }}
                          className="ws-select text-xs"
                        >
                          <option value="">Select dataset version</option>
                          {datasets.flatMap((ds) =>
                            (ds.versions || []).map((v) => (
                              <option key={v.id} value={v.id}>
                                {ds.name} (v{v.version_number})
                              </option>
                            )),
                          )}
                        </select>
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Dataset Split</span>
                        <select value={planSplitId} onChange={(e) => setPlanSplitId(e.target.value)} className="ws-select text-xs">
                          <option value="">Select split</option>
                          {selectedDatasetSplits.map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name} ({s.strategy})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Compute Environment</span>
                        <select value={planEnvId} onChange={(e) => setPlanEnvId(e.target.value)} className="ws-select text-xs">
                          <option value="">Select environment</option>
                          {environments.map((env) => (
                            <option key={env.id} value={env.id}>
                              {env.environment_name} ({env.framework} · {env.device_type})
                            </option>
                          ))}
                        </select>
                      </label>
                      {!readOnly && (
                        <div className="md:col-span-3 flex justify-end">
                          <button
                            type="button"
                            disabled={!planVersionId || !planSplitId || !planEnvId || Boolean(busyAction)}
                            onClick={() =>
                              runAction('save plan', () =>
                                saveWorkspaceExperimentPlan(workspace.id, {
                                  dataset_version_id: planVersionId,
                                  dataset_split_id: planSplitId,
                                  environment_id: planEnvId,
                                  mark_completed: true,
                                }),
                              )
                            }
                            className="ws-btn-primary px-4 py-2 text-xs"
                          >
                            <Check size={13} /> Lock Experiment Plan
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </section>
              )}

              {activeStage === 'implementation' && (
                <section className="ws-card space-y-4 p-5">
                  <h2 className="text-base font-semibold ws-title">Stage 6 — Code Generation &amp; Implementation Workspace</h2>
                  <p className="text-xs ws-muted">Generates editable framework source files from the approved architecture. Generated code runs strictly in Phase 6 sandbox workers, never inside the API process.</p>

                  {!approvedModels.length ? (
                    <p className="text-xs ws-muted">Approve a Model Architecture in Stage 4 before generating research source code.</p>
                  ) : (
                    <>
                      {!readOnly && (
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={Boolean(busyAction)}
                            onClick={() =>
                              runAction('generate code', () =>
                                generateWorkspaceCode(workspace.id, {
                                  model_design_id: workspace.selected_model_design_id || approvedModels[0].id,
                                  dataset_split_id: workspace.selected_dataset_split_id || undefined,
                                }),
                              )
                            }
                            className="ws-btn-primary px-4 py-2 text-xs"
                          >
                            {busyAction === 'generate code' ? <LoaderCircle size={13} className="animate-spin" /> : <Code2 size={13} />}
                            Generate Code Project from Approved Architecture
                          </button>
                        </div>
                      )}

                      {codeProjects.map((cp) => (
                        <div key={cp.id} className="ws-card-inset space-y-2 p-4">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <h3 className="text-sm font-semibold ws-title">{cp.name} ({cp.framework})</h3>
                            <span className="rounded px-2 py-0.5 text-[10px] font-semibold" style={statusTone(cp.review_status === 'approved' ? 'approved' : cp.validation_status)}>
                              approval: {cp.review_status} · validation: {cp.validation_status}
                            </span>
                          </div>
                          {!readOnly && cp.review_status !== 'approved' && (
                            <button
                              type="button"
                              disabled={Boolean(busyAction)}
                              onClick={() => runAction('approve code', () => approveWorkspaceCode(workspace.id, cp.id))}
                              className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                            >
                              <Check size={12} /> Approve Code for Sandboxed Execution
                            </button>
                          )}
                        </div>
                      ))}
                    </>
                  )}
                </section>
              )}

              {activeStage === 'evaluation' && (
                <section className="ws-card space-y-4 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="text-base font-semibold ws-title">Stage 7 — Sandboxed Execution, Experiments &amp; Evaluation</h2>
                      <p className="text-xs ws-muted">Launch reproducible experiments in isolated sandbox containers and inspect quantitative evaluation reports.</p>
                    </div>
                    <div className="flex gap-2">
                      <Link to={`/projects/${encodeURIComponent(projectId)}/experiments`} className="ws-btn-secondary px-3 py-1.5 text-xs">
                        <FlaskConical size={13} /> Full Experiments View
                      </Link>
                      <Link to={`/projects/${encodeURIComponent(projectId)}/evaluations`} className="ws-btn-secondary px-3 py-1.5 text-xs">
                        Evaluation &amp; Stats
                      </Link>
                    </div>
                  </div>

                  {!readOnly && activeMethodology && approvedModels[0] && activeCodeProject && workspace.selected_dataset_version_id && workspace.selected_dataset_split_id && workspace.selected_environment_id && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault()
                        const payload = {
                          name: expName.trim(),
                          research_objective: expObjective.trim() || snapMeta.title,
                          configuration: {
                            hypothesis_id: workspace.selected_hypothesis_id || approvedHypotheses[0]?.id,
                            solution_design_id: workspace.selected_solution_id || approvedSolutions[0]?.id,
                            methodology_id: activeMethodology.id,
                            model_design_id: approvedModels[0].id,
                            architecture_version_id:
                              workspace.selected_architecture_version_id ||
                              approvedModels[0].versions?.[approvedModels[0].versions.length - 1]?.id ||
                              approvedModels[0].latest_version_id,
                            code_project_id: activeCodeProject.id,
                            code_generation_version_id:
                              workspace.selected_code_version_id ||
                              activeCodeProject.versions?.[activeCodeProject.versions.length - 1]?.id ||
                              activeCodeProject.latest_version_id,
                            dataset_version_id: workspace.selected_dataset_version_id,
                            dataset_split_id: workspace.selected_dataset_split_id,
                            environment_id: workspace.selected_environment_id,
                            framework: approvedModels[0].framework || 'pytorch',
                            random_seed: Number(expSeed) || 42,
                          },
                        }
                        runAction('create experiment', () => createWorkspaceExperiment(workspace.id, payload)).then((res) => {
                          if (res) {
                            setExpName('')
                            setNotice('Created reproducible experiment bound to verified snapshot provenance.')
                          }
                        })
                      }}
                      className="ws-card-inset grid gap-3 p-4 md:grid-cols-3"
                    >
                      <label className="space-y-1">
                        <span className="ws-label">Experiment Name *</span>
                        <input required value={expName} onChange={(e) => setExpName(e.target.value)} className="ws-input text-xs" placeholder="Run 1 — Verified Gap Model" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Objective *</span>
                        <input required value={expObjective} onChange={(e) => setExpObjective(e.target.value)} className="ws-input text-xs" placeholder="Evaluate hypothesis under controlled seed" />
                      </label>
                      <label className="space-y-1">
                        <span className="ws-label">Seed</span>
                        <input type="number" value={expSeed} onChange={(e) => setExpSeed(e.target.value)} className="ws-input text-xs" />
                      </label>
                      <div className="md:col-span-3 flex justify-end">
                        <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-2 text-xs">
                          <Plus size={13} /> Create Controlled Experiment
                        </button>
                      </div>
                    </form>
                  )}

                  {experiments.map((exp) => (
                    <div key={exp.id} className="ws-card-inset space-y-2 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-semibold ws-title">{exp.name}</h3>
                          <p className="text-[11px] ws-muted">{exp.research_objective} · runs: {(exp.runs || []).length}</p>
                        </div>
                        {!readOnly && exp.current_config_version_id && (
                          <button
                            type="button"
                            disabled={Boolean(busyAction)}
                            onClick={() =>
                              runAction('dispatch run', () =>
                                submitWorkspaceExperimentRun(workspace.id, exp.id, {
                                  config_version_id: exp.current_config_version_id,
                                  execution_type: 'training',
                                }),
                              )
                            }
                            className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                          >
                            <Play size={12} /> Dispatch Sandboxed Run
                          </button>
                        )}
                      </div>
                      {(exp.runs || []).map((r) => (
                        <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded border ws-border-subtle px-3 py-2 text-[11px]">
                          <span className="ws-title">Run #{r.run_number} ({r.status})</span>
                          {!readOnly && r.status === 'succeeded' && (
                            <div className="flex items-center gap-2">
                              <select value={evalSplitName} onChange={(e) => setEvalSplitName(e.target.value)} className="ws-select !min-h-6 text-[10px]">
                                <option value="validation">validation</option>
                                <option value="test">test</option>
                              </select>
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() => runAction('evaluate run', () => evaluateWorkspaceRun(workspace.id, r.id, { split_name: evalSplitName }))}
                                className="ws-btn-secondary !min-h-6 px-2 text-[10px]"
                              >
                                Run Evaluation
                              </button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  ))}

                  {evaluations.length > 0 && (
                    <div className="ws-card-inset p-4">
                      <p className="ws-label">Recorded Evaluations ({evaluations.length})</p>
                      <div className="mt-2 space-y-1.5">
                        {evaluations.map((ev) => (
                          <div key={ev.id} className="text-xs ws-title">
                            Split <strong>{ev.split_name}</strong>: {(ev.metrics || []).map((m) => `${m.metric_name}=${m.metric_value}`).join(', ') || 'recorded'}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </section>
              )}

              {/* Audit Trail */}
              {Array.isArray(workspace.stage_history) && workspace.stage_history.length > 0 && (
                <section className="ws-card p-4">
                  <p className="ws-label">Development Stage &amp; Revision Audit Trail ({workspace.stage_history.length})</p>
                  <div className="mt-2 space-y-1.5">
                    {workspace.stage_history.slice(-8).reverse().map((entry, idx) => (
                      <div key={idx} className="flex flex-wrap items-center justify-between gap-2 text-[11px] ws-muted">
                        <span>
                          <strong className="ws-title">{entry.action}</strong>
                          {entry.from_stage && entry.to_stage ? ` (${entry.from_stage} -> ${entry.to_stage})` : ''}
                          {entry.note ? ` — ${entry.note}` : ''}
                        </span>
                        <span className="ws-subtle-text">{entry.timestamp ? new Date(entry.timestamp).toLocaleString() : ''}</span>
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  )
}
