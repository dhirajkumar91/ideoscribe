import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Menu } from 'lucide-react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import ThemeToggle from '../ThemeToggle'
import TokenUsageIndicator from '../TokenUsageIndicator'
import ResearchSubNav from '../ui/ResearchSubNav'
import CreateExperimentDialog from './CreateExperimentDialog'
import ExperimentArtifactsPanel from './ExperimentArtifactsPanel'
import ExperimentComparisonView from './ExperimentComparisonView'
import ExperimentConfigurationEditor from './ExperimentConfigurationEditor'
import ExperimentDetails from './ExperimentDetails'
import ExperimentLineageGraph from './ExperimentLineageGraph'
import ExperimentList from './ExperimentList'
import ExperimentMetricsPanel from './ExperimentMetricsPanel'
import ExperimentRunDetails from './ExperimentRunDetails'
import ExperimentRunHistory from './ExperimentRunHistory'
import ExperimentVersionHistory from './ExperimentVersionHistory'
import ReproducibilityPanel from './ReproducibilityPanel'
import {
  addExperimentLineage,
  archiveExperiment,
  cancelExperimentRun,
  compareExperiments,
  createExperiment,
  createExperimentConfig,
  diffExperimentConfig,
  getExecutionLogs,
  getExperiment,
  getExperimentLineage,
  getExperimentRun,
  getRunReproducibility,
  listCodeProjects,
  listEnvironments,
  listExperiments,
  listHypotheses,
  listModelDesigns,
  listRunArtifacts,
  listRunMetrics,
  recordRunMetric,
  retryExperimentRun,
  submitExperimentRun,
  updateExperiment,
  verifyRunReproducibility,
} from '../../services/experimentService'
import { syncProject } from '../../services/researchWorkspaceService'

export default function ExperimentDashboard() {
  const { projectId } = useParams()
  const { projects = [], openMobileMenu } = useOutletContext() || {}
  const project = projects.find((item) => item.id === projectId)

  const [experiments, setExperiments] = useState([])
  const [selectedExperimentId, setSelectedExperimentId] = useState(null)
  const [selectedExperiment, setSelectedExperiment] = useState(null)
  const [selectedConfigId, setSelectedConfigId] = useState(null)
  const [selectedRunId, setSelectedRunId] = useState(null)
  const [selectedRun, setSelectedRun] = useState(null)
  const [runLogs, setRunLogs] = useState([])
  const [runMetrics, setRunMetrics] = useState([])
  const [runArtifacts, setRunArtifacts] = useState([])
  const [runRepro, setRunRepro] = useState(null)
  const [lineage, setLineage] = useState(null)
  const [compareIds, setCompareIds] = useState([])
  const [comparisonResult, setComparisonResult] = useState(null)
  const [sourceOptions, setSourceOptions] = useState({})
  const [createOpen, setCreateOpen] = useState(false)
  const [loadingList, setLoadingList] = useState(true)
  const [comparing, setComparing] = useState(false)
  const [error, setError] = useState('')
  const [permissionDenied, setPermissionDenied] = useState(false)

  useEffect(() => {
    let active = true
    async function loadProjectData() {
      setLoadingList(true)
      setError('')
      setPermissionDenied(false)
      try {
        if (project) {
          await syncProject(project)
        }
        const res = await listExperiments(projectId)
        if (!active) return
        const items = res.experiments || []
        setExperiments(items)
        if (items.length && !items.some((e) => e.id === selectedExperimentId)) {
          setSelectedExperimentId(items[0].id)
        } else if (!items.length) {
          setSelectedExperimentId(null)
          setSelectedExperiment(null)
        }
        const [hyp, designs, cp, envs] = await Promise.all([
          listHypotheses(projectId).catch(() => ({ hypotheses: [] })),
          listModelDesigns(projectId).catch(() => ({ model_designs: [] })),
          listCodeProjects(projectId).catch(() => ({ code_projects: [] })),
          listEnvironments().catch(() => ({ environments: [] })),
        ])
        if (!active) return
        setSourceOptions({
          hypotheses: hyp.hypotheses || hyp.items || [],
          modelDesigns: designs.model_designs || designs.items || [],
          codeProjects: cp.code_projects || cp.items || [],
          environments: envs.environments || envs.items || [],
        })
      } catch (err) {
        if (!active) return
        if (err.status === 403 || err.status === 401) setPermissionDenied(true)
        setError(err.message || 'Could not load project experiments.')
      } finally {
        if (active) setLoadingList(false)
      }
    }
    if (projectId) loadProjectData()
    return () => { active = false }
  }, [projectId]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let active = true
    async function loadExperimentDetails() {
      if (!selectedExperimentId) return
      try {
        const [exp, lin] = await Promise.all([
          getExperiment(selectedExperimentId),
          getExperimentLineage(selectedExperimentId).catch(() => null),
        ])
        if (!active) return
        setSelectedExperiment(exp)
        setLineage(lin)
        setSelectedConfigId(exp.current_config_version_id || exp.config_versions?.[0]?.id || null)
        const firstRun = exp.runs?.[0] || null
        setSelectedRunId(firstRun?.id || null)
      } catch (err) {
        if (!active) return
        if (err.status === 403 || err.status === 401) setPermissionDenied(true)
        setError(err.message || 'Could not load experiment details.')
      }
    }
    loadExperimentDetails()
    return () => { active = false }
  }, [selectedExperimentId])

  useEffect(() => {
    let active = true
    async function loadRunBundle() {
      if (!selectedRunId) {
        setSelectedRun(null)
        setRunLogs([])
        setRunMetrics([])
        setRunArtifacts([])
        setRunRepro(null)
        return
      }
      try {
        const [run, metrics, arts, repro] = await Promise.all([
          getExperimentRun(selectedRunId),
          listRunMetrics(selectedRunId).catch(() => ({ metrics: [] })),
          listRunArtifacts(selectedRunId).catch(() => ({ artifacts: [] })),
          getRunReproducibility(selectedRunId).catch(() => null),
        ])
        if (!active) return
        setSelectedRun(run)
        setRunMetrics(metrics.metrics || [])
        setRunArtifacts(arts.artifacts || [])
        setRunRepro(repro)
        if (run?.execution_job_id) {
          const logsRes = await getExecutionLogs(run.execution_job_id).catch(() => ({ entries: [] }))
          if (active) setRunLogs(logsRes.entries || [])
        }
      } catch (err) {
        if (!active) return
        setError(err.message || 'Could not load run bundle.')
      }
    }
    loadRunBundle()
    return () => { active = false }
  }, [selectedRunId])

  const activeConfigVersion = useMemo(() => {
    const versions = selectedExperiment?.config_versions || []
    return versions.find((v) => v.id === selectedConfigId) || versions[0] || null
  }, [selectedExperiment, selectedConfigId])

  async function refreshListAndCurrent(focusId = selectedExperimentId) {
    const listRes = await listExperiments(projectId)
    setExperiments(listRes.experiments || [])
    if (focusId) {
      const exp = await getExperiment(focusId)
      setSelectedExperimentId(focusId)
      setSelectedExperiment(exp)
    }
  }

  async function handleCreateExperiment(payload) {
    const created = await createExperiment(projectId, payload)
    await refreshListAndCurrent(created.id)
  }

  async function handleUpdateExperiment(expId, changes) {
    await updateExperiment(expId, changes)
    await refreshListAndCurrent(expId)
  }

  async function handleArchiveExperiment(expId) {
    await archiveExperiment(expId)
    await refreshListAndCurrent(expId)
  }

  async function handleSaveNewConfig(expId, payload) {
    const cfg = await createExperimentConfig(expId, payload)
    await refreshListAndCurrent(expId)
    setSelectedConfigId(cfg.id)
  }

  async function handleSubmitRun(expId, payload) {
    const run = await submitExperimentRun(expId, payload)
    await refreshListAndCurrent(expId)
    setSelectedRunId(run.id)
  }

  async function handleCancelRun(runId) {
    const updated = await cancelExperimentRun(runId)
    setSelectedRun(updated)
    await refreshListAndCurrent(selectedExperimentId)
  }

  async function handleRetryRun(runId) {
    const retried = await retryExperimentRun(runId)
    await refreshListAndCurrent(selectedExperimentId)
    setSelectedRunId(retried.id)
  }

  async function handleRecordMetric(runId, payload) {
    await recordRunMetric(runId, payload)
    const metricsRes = await listRunMetrics(runId)
    setRunMetrics(metricsRes.metrics || [])
  }

  async function handleAddLineage(expId, payload) {
    await addExperimentLineage(expId, payload)
    const lin = await getExperimentLineage(expId)
    setLineage(lin)
  }

  async function handleCompare() {
    setComparing(true)
    setError('')
    try {
      const res = await compareExperiments({ experiment_ids: compareIds })
      setComparisonResult(res)
    } catch (err) {
      setError(err.message || 'Could not compare experiments.')
    } finally {
      setComparing(false)
    }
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
          <Link to={`/projects/${encodeURIComponent(projectId)}`} className="ws-btn-ghost inline-flex items-center gap-1 px-2.5 text-xs font-medium">
            <ArrowLeft size={13} /> Workspace
          </Link>
          <span className="hidden h-4 w-px ws-divider sm:inline-block" aria-hidden="true" />
          <h1 className="truncate text-base font-semibold tracking-tight ws-title sm:text-lg">
            {project?.name ? `${project.name} · Experiments` : 'Project Experiments'}
          </h1>
          <span className="hidden h-4 w-px ws-divider sm:inline-block" aria-hidden="true" />
          <ResearchSubNav projectId={projectId} activeKey="experiments" />
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <TokenUsageIndicator projectId={projectId} scope="project" />
          <ThemeToggle />
        </div>
      </header>

      {permissionDenied ? (
        <div className="ws-alert-error m-6 rounded-xl p-6 text-sm">
          Permission denied: you do not have access to experiments in this research project.
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[300px_minmax(0,1fr)]">
          <ExperimentList
            experiments={experiments}
            selectedExperimentId={selectedExperimentId}
            compareIds={compareIds}
            onSelect={setSelectedExperimentId}
            onToggleCompare={(id) => setCompareIds((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id])}
            onCreateClick={() => setCreateOpen(true)}
            loading={loadingList}
          />

          <main className="ws-scrollbar min-h-0 space-y-4 overflow-y-auto p-4 sm:p-5">
            {error && (
              <p className="ws-alert-error rounded-lg px-3 py-2 text-xs">{error}</p>
            )}

            {selectedExperiment ? (
              <>
                <ExperimentDetails
                  experiment={selectedExperiment}
                  onUpdate={handleUpdateExperiment}
                  onArchive={handleArchiveExperiment}
                />

                <ExperimentConfigurationEditor
                  key={activeConfigVersion?.id || 'empty-cfg'}
                  experiment={selectedExperiment}
                  activeConfigVersion={activeConfigVersion}
                  onSaveNewVersion={handleSaveNewConfig}
                />

                <ExperimentVersionHistory
                  experimentId={selectedExperiment.id}
                  versions={selectedExperiment.config_versions || []}
                  selectedConfigId={activeConfigVersion?.id}
                  onSelectConfig={setSelectedConfigId}
                  onDiffConfig={diffExperimentConfig}
                />

                <ExperimentRunHistory
                  experiment={selectedExperiment}
                  selectedConfigVersion={activeConfigVersion}
                  runs={selectedExperiment.runs || []}
                  selectedRunId={selectedRunId}
                  onSelectRun={setSelectedRunId}
                  onSubmitRun={handleSubmitRun}
                  onCancelRun={handleCancelRun}
                  onRetryRun={handleRetryRun}
                />

                <ExperimentRunDetails
                  run={selectedRun}
                  logs={runLogs}
                  onRefreshRun={async (rid) => setSelectedRun(await getExperimentRun(rid))}
                />

                <ExperimentMetricsPanel
                  run={selectedRun}
                  metrics={runMetrics}
                  onRecordMetric={handleRecordMetric}
                />

                <ExperimentArtifactsPanel artifacts={runArtifacts} />

                <ReproducibilityPanel
                  runId={selectedRunId}
                  manifestRecord={runRepro}
                  onVerify={verifyRunReproducibility}
                />

                <ExperimentLineageGraph
                  experimentId={selectedExperiment.id}
                  experiments={experiments}
                  lineage={lineage}
                  onAddLineage={handleAddLineage}
                />
              </>
            ) : !loadingList && (
              <div className="ws-card p-8 text-center">
                <h2 className="text-base font-semibold ws-title">Select or Create an Experiment</h2>
                <p className="mt-1 text-xs ws-muted">
                  Organize controlled runs, immutable hyperparameter versions, reproducibility manifests, metrics, and comparisons inside this project.
                </p>
              </div>
            )}

            <ExperimentComparisonView
              compareIds={compareIds}
              comparisonResult={comparisonResult}
              onRunComparison={handleCompare}
              comparing={comparing}
            />
          </main>
        </div>
      )}

      <CreateExperimentDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreate={handleCreateExperiment}
        sourceOptions={sourceOptions}
      />
    </div>
  )
}
