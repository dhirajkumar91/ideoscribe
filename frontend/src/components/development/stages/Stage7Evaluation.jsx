import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  BarChart3,
  Check,
  CheckCircle2,
  Columns2,
  FlaskConical,
  LoaderCircle,
  Play,
  Plus,
  ShieldAlert,
  TrendingUp,
} from 'lucide-react'
import {
  ConfirmationDialog,
  DevelopmentCard,
  EmptyState,
  MetricCard,
  StageHeader,
  StatusBadge,
} from '../ui/DevPrimitives'
import {
  createWorkspaceExperiment,
  evaluateWorkspaceRun,
  submitWorkspaceExperimentRun,
  transitionDevelopmentStage,
} from '../../../services/gapDevelopmentService'
import { compareExperiments } from '../../../services/experimentService'
import {
  approveOptimizationProposal,
  compareEvaluations,
  createAblationStudy,
  createOptimizationProposal,
  createRobustnessEvaluation,
  rejectOptimizationProposal,
  runErrorAnalysis,
  runStatisticalAnalysis,
} from '../../../services/evaluationService'
import {
  buildExperimentRunDispatchPayload,
  resolveStage7ExperimentBinding,
} from '../../../utils/gapDevelopment'

const ANALYSIS_TABS = [
  { key: 'metrics', label: 'Metrics Overview' },
  { key: 'compare', label: 'Compare Runs' },
  { key: 'stats', label: 'Statistical & Error Analysis' },
  { key: 'ablation', label: 'Ablations & Robustness' },
  { key: 'optimize', label: 'Optimization Proposals' },
]

export default function Stage7Evaluation({
  projectId,
  workspace,
  snapMeta,
  approvedHypotheses = [],
  approvedSolutions = [],
  activeMethodology = null,
  approvedModels = [],
  approvedCodeProjects = [],
  experiments = [],
  evaluations = [],
  readOnly = false,
  busyAction = '',
  runAction,
  setNotice,
}) {
  const [activeTab, setActiveTab] = useState('metrics')
  const [expName, setExpName] = useState('')
  const [expObjective, setExpObjective] = useState('')
  const [expSeed, setExpSeed] = useState(42)
  const [evalSplitName, setEvalSplitName] = useState('validation')

  const [pendingRunDispatch, setPendingRunDispatch] = useState(null)
  const [selectedExpCompare, setSelectedExpCompare] = useState([])
  const [compareOut, setCompareOut] = useState(null)
  const [selectedEvalCompare, setSelectedEvalCompare] = useState([])
  const [evalCompareOut, setEvalCompareOut] = useState(null)

  const [statsOut, setStatsOut] = useState(null)
  const [errorOut, setErrorOut] = useState(null)
  const [ablationOut, setAblationOut] = useState(null)
  const [robustOut, setRobustOut] = useState(null)
  const [proposalTitle, setProposalTitle] = useState('')
  const [proposalRationale, setProposalRationale] = useState('')
  const [proposals, setProposals] = useState([])
  const [bindingError, setBindingError] = useState('')

  const binding = useMemo(
    () =>
      resolveStage7ExperimentBinding({
        workspace,
        approvedModels,
        approvedCodeProjects,
        allCodeProjects: workspace?.artifacts?.code_projects || approvedCodeProjects,
      }),
    [workspace, approvedModels, approvedCodeProjects],
  )
  const activeModelDesign = binding.modelDesign
  const activeCodeProject = binding.codeProject
  const activeCodeVersion = binding.codeVersion
  const canCreateExperiment = Boolean(
    !readOnly &&
      activeMethodology &&
      binding.valid &&
      workspace.selected_dataset_version_id &&
      workspace.selected_dataset_split_id &&
      workspace.selected_environment_id,
  )

  const allRuns = useMemo(
    () =>
      experiments.flatMap((e) =>
        (e.runs || []).map((r) => ({ ...r, experiment_name: e.name, experiment_id: e.id })),
      ),
    [experiments],
  )
  const succeededRuns = useMemo(() => allRuns.filter((r) => r.status === 'succeeded'), [allRuns])

  const separatedMetrics = useMemo(() => {
    const grouped = { train: [], validation: [], test: [] }
    for (const ev of evaluations) {
      const split = String(ev.split_name || 'validation').toLowerCase()
      const bucket = split.includes('train') ? 'train' : split.includes('test') ? 'test' : 'validation'
      for (const m of ev.metrics || []) {
        grouped[bucket].push({
          ...m,
          evaluation_id: ev.id,
          split_name: ev.split_name,
        })
      }
    }
    return grouped
  }, [evaluations])

  const canCompleteWorkflow = Boolean(
    !readOnly &&
      approvedHypotheses.length > 0 &&
      approvedSolutions.length > 0 &&
      activeMethodology &&
      approvedModels.length > 0 &&
      workspace.selected_dataset_split_id &&
      workspace.selected_environment_id &&
      approvedCodeProjects.length > 0 &&
      evaluations.length > 0 &&
      workspace.status !== 'completed',
  )

  const handleCreateExperiment = (e) => {
    e.preventDefault()
    setBindingError('')
    if (!binding.valid || !activeModelDesign || !activeCodeProject || !activeCodeVersion?.id) {
      setBindingError(
        binding.error ||
          'A consistent, approved model design, code project, and code generation version are required before creating an experiment.',
      )
      return
    }
    if (
      activeCodeVersion.code_project_id &&
      String(activeCodeVersion.code_project_id) !== String(activeCodeProject.id)
    ) {
      setBindingError('Selected code generation version does not belong to the selected code project.')
      return
    }
    if (!canCreateExperiment) return
    const payload = {
      name: expName.trim(),
      research_objective: expObjective.trim() || snapMeta.title,
      configuration: {
        hypothesis_id: workspace.selected_hypothesis_id || approvedHypotheses[0]?.id,
        solution_design_id: workspace.selected_solution_id || approvedSolutions[0]?.id,
        methodology_id: activeMethodology.id,
        model_design_id: activeModelDesign.id,
        architecture_version_id: binding.architectureVersionId,
        code_project_id: activeCodeProject.id,
        code_generation_version_id: activeCodeVersion.id,
        dataset_version_id: workspace.selected_dataset_version_id,
        dataset_split_id: workspace.selected_dataset_split_id,
        environment_id: workspace.selected_environment_id,
        framework: activeCodeProject.framework || activeModelDesign.framework || 'pytorch',
        random_seed: Number(expSeed) || 42,
      },
    }
    runAction('create experiment', () => createWorkspaceExperiment(workspace.id, payload)).then((res) => {
      if (res) {
        setExpName('')
        setExpObjective('')
        setNotice?.('Created controlled experiment bound to verified snapshot provenance.')
      }
    })
  }

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={7}
        title="Experiments and results"
        description="Run your experiments and evaluate the measured results. Test results are never used to tune the model, so they stay honest."
        status={workspace?.status === 'completed' ? 'completed' : workspace?.stage_statuses?.evaluation || 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Experiments" value={experiments.length} />
            <MetricCard label="Succeeded Runs" value={succeededRuns.length} accent={succeededRuns.length > 0 ? '#10b981' : undefined} />
            <MetricCard label="Evaluations" value={evaluations.length} />
          </div>
        }
        actions={
          <div className="flex flex-wrap gap-2">
            <Link to={`/projects/${encodeURIComponent(projectId)}/experiments`} className="ws-btn-secondary px-3 py-1.5 text-xs">
              <FlaskConical size={13} /> See all runs
            </Link>
            <Link to={`/projects/${encodeURIComponent(projectId)}/evaluations`} className="ws-btn-secondary px-3 py-1.5 text-xs">
              <BarChart3 size={13} /> Detailed results &amp; statistics
            </Link>
          </div>
        }
      />

      {/* Experiment Creation Form */}
      {canCreateExperiment ? (
        <DevelopmentCard
          title="Create an experiment"
          subtitle="Uses everything you approved, with fixed settings, so it can be repeated."
        >
          {(binding.warnings.length > 0 || bindingError) && (
            <div className="mb-3 space-y-1.5 text-xs">
              {binding.warnings.map((w, i) => (
                <div key={i} className="ws-card-inset flex items-center gap-2 px-3 py-2 text-amber-300">
                  <ShieldAlert size={13} className="shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
              {bindingError && (
                <div className="ws-alert-error rounded px-3 py-2">{bindingError}</div>
              )}
            </div>
          )}
          <form onSubmit={handleCreateExperiment} className="grid gap-3 @2xl:grid-cols-4">
            <label className="space-y-1">
              <span className="ws-label">Experiment Name *</span>
              <input required value={expName} onChange={(e) => setExpName(e.target.value)} className="ws-input text-xs" placeholder="Run 1 — Baseline vs Custom" />
            </label>
            <label className="space-y-1 @2xl:col-span-2">
              <span className="ws-label">Scientific Objective *</span>
              <input required value={expObjective} onChange={(e) => setExpObjective(e.target.value)} className="ws-input text-xs" placeholder="Evaluate unseen-speaker generalization" />
            </label>
            <label className="space-y-1">
              <span className="ws-label">Seed</span>
              <input type="number" value={expSeed} onChange={(e) => setExpSeed(e.target.value)} className="ws-input text-xs tabular-nums" />
            </label>
            <div className="@2xl:col-span-4 flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-[11px] ws-subtle-text">
                Code: {activeCodeProject.id.slice(0, 8)} · v{activeCodeVersion?.version_number || '?'} ({activeCodeVersion?.id?.slice(0, 8)}) · Model: {activeModelDesign?.id?.slice(0, 8)}
              </span>
              <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-2 text-xs">
                {busyAction === 'create experiment' ? <LoaderCircle size={13} className="animate-spin" /> : <Plus size={13} />}
                Create Versioned Experiment
              </button>
            </div>
          </form>
        </DevelopmentCard>
      ) : (
        <div className="ws-card-inset flex items-center gap-2.5 p-3.5 text-xs ws-muted">
          <ShieldAlert size={14} className="text-amber-400 shrink-0" />
          <span>
            {binding.error ||
              'Creating new experiments requires approved architecture (Stage 4), locked dataset/split/environment plan (Stage 5), and approved code (Stage 6).'}
          </span>
        </div>
      )}

      {/* Experiments & Runs List */}
      <DevelopmentCard title={`Experiments & Sandbox Runs (${experiments.length})`}>
        {experiments.length === 0 ? (
          <EmptyState
            icon={FlaskConical}
            title="No experiments yet"
            description="Create an experiment above, then start a run."
          />
        ) : (
          <div className="space-y-3">
            {experiments.map((exp) => (
              <div key={exp.id} className="ws-card-inset space-y-2.5 p-3.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium ws-title">{exp.name}</span>
                      <StatusBadge status={exp.status || 'active'} />
                    </div>
                    <p className="mt-0.5 ws-muted">{exp.research_objective}</p>
                  </div>
                  {!readOnly && exp.current_config_version_id && (
                    <button
                      type="button"
                      disabled={Boolean(busyAction)}
                      onClick={() => setPendingRunDispatch(exp)}
                      className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                    >
                      <Play size={12} /> Dispatch Sandboxed Run
                    </button>
                  )}
                </div>

                {(exp.runs || []).length > 0 && (
                  <div className="space-y-1.5 border-t pt-2.5" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                    {exp.runs.map((r) => (
                      <div key={r.id} className="ws-card flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-[11px]">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold ws-title">Run #{r.run_number}</span>
                          <StatusBadge status={r.status} />
                          <span className="ws-subtle-text">{r.execution_type || 'training'}</span>
                        </div>
                        {!readOnly && r.status === 'succeeded' && (
                          <div className="flex items-center gap-2">
                            <select
                              value={evalSplitName}
                              onChange={(e) => setEvalSplitName(e.target.value)}
                              className="ws-select !min-h-6 text-[10px]"
                            >
                              <option value="validation">validation</option>
                              <option value="test">test (final reporting only)</option>
                            </select>
                            <button
                              type="button"
                              disabled={Boolean(busyAction)}
                              onClick={() =>
                                runAction('evaluate run', () =>
                                  evaluateWorkspaceRun(workspace.id, r.id, { split_name: evalSplitName }),
                                ).then((res) => {
                                  if (res) setNotice?.(`Evaluated Run #${r.run_number} on ${evalSplitName} split.`)
                                })
                              }
                              className="ws-btn-secondary !min-h-6 px-2.5 text-[11px]"
                            >
                              Evaluate Run
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </DevelopmentCard>

      {/* Evaluation & Scientific Analysis Tabs */}
      <DevelopmentCard title="Results" subtitle="Only measured results are shown. Nothing is made up.">
        <div className="mb-4 flex flex-wrap gap-1.5 border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
          {ANALYSIS_TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setActiveTab(t.key)}
              className={`ws-nav-pill ${activeTab === t.key ? 'ws-nav-pill-active' : ''}`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {activeTab === 'metrics' && (
          evaluations.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="No results yet"
              description="Start a run above, then evaluate it once it finishes."
            />
          ) : (
            <div className="grid gap-3 @2xl:grid-cols-3">
              {(['train', 'validation', 'test']).map((splitKey) => {
                const items = separatedMetrics[splitKey]
                return (
                  <div key={splitKey} className="ws-card-inset space-y-2 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-medium capitalize ws-title">{splitKey} Split Metrics</span>
                      {splitKey === 'test' && (
                        <StatusBadge status="warning" label="Final Report Only" />
                      )}
                    </div>
                    {items.length === 0 ? (
                      <p className="text-[11px] ws-subtle-text">No {splitKey} metrics evaluated.</p>
                    ) : (
                      <div className="space-y-1.5">
                        {items.map((m, idx) => (
                          <div key={idx} className="flex items-center justify-between rounded border px-2.5 py-1.5" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                            <span className="ws-muted">{m.metric_name}</span>
                            <span className="font-mono font-semibold tabular-nums ws-title">
                              {typeof m.metric_value === 'number' ? m.metric_value.toFixed(4) : m.metric_value}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )
        )}

        {activeTab === 'compare' && (
          <div className="space-y-4 text-xs">
            {experiments.length >= 2 ? (
              <div className="ws-card-inset space-y-3 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium ws-title">Compare Experiment Configurations &amp; Outcomes</span>
                  <button
                    type="button"
                    disabled={selectedExpCompare.length < 2 || Boolean(busyAction)}
                    onClick={() =>
                      runAction('compare experiments', () =>
                        compareExperiments({ experiment_ids: selectedExpCompare }),
                      ).then((res) => {
                        if (res) setCompareOut(res)
                      })
                    }
                    className="ws-btn-primary !min-h-7 px-3 text-[11px]"
                  >
                    <Columns2 size={12} /> Compare Selected ({selectedExpCompare.length})
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {experiments.map((e) => {
                    const checked = selectedExpCompare.includes(e.id)
                    return (
                      <label key={e.id} className="ws-card flex cursor-pointer items-center gap-2 px-3 py-1.5">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setSelectedExpCompare((prev) =>
                              checked ? prev.filter((id) => id !== e.id) : [...prev, e.id],
                            )
                          }
                          className="ws-checkbox"
                        />
                        <span className="ws-title">{e.name}</span>
                      </label>
                    )
                  })}
                </div>
                {compareOut && (
                  <pre className="ws-scrollbar max-h-60 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                    {JSON.stringify(compareOut, null, 2)}
                  </pre>
                )}
              </div>
            ) : (
              <p className="ws-subtle-text">Create at least 2 experiments to compare configurations and runs.</p>
            )}

            {evaluations.length >= 2 && (
              <div className="ws-card-inset space-y-3 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium ws-title">Compare Measured Evaluations</span>
                  <button
                    type="button"
                    disabled={selectedEvalCompare.length < 2 || Boolean(busyAction)}
                    onClick={() =>
                      runAction('compare evaluations', () =>
                        compareEvaluations({ evaluation_ids: selectedEvalCompare }),
                      ).then((res) => {
                        if (res) setEvalCompareOut(res)
                      })
                    }
                    className="ws-btn-secondary !min-h-7 px-3 text-[11px]"
                  >
                    Compare Evaluations ({selectedEvalCompare.length})
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {evaluations.map((ev) => {
                    const checked = selectedEvalCompare.includes(ev.id)
                    return (
                      <label key={ev.id} className="ws-card flex cursor-pointer items-center gap-2 px-3 py-1.5">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setSelectedEvalCompare((prev) =>
                              checked ? prev.filter((id) => id !== ev.id) : [...prev, ev.id],
                            )
                          }
                          className="ws-checkbox"
                        />
                        <span className="ws-title">{ev.split_name} ({ev.id.slice(0, 8)})</span>
                      </label>
                    )
                  })}
                </div>
                {evalCompareOut && (
                  <pre className="ws-scrollbar max-h-60 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                    {JSON.stringify(evalCompareOut, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </div>
        )}

        {activeTab === 'stats' && (
          evaluations.length === 0 ? (
            <EmptyState icon={TrendingUp} title="Statistics appear after your first evaluation" description="Run an evaluation on a succeeded experiment run first." />
          ) : (
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() =>
                    runAction('statistical analysis', () =>
                      runStatisticalAnalysis(evaluations[0].id, { baseline_evaluation_id: evaluations[1]?.id || null }),
                    ).then((res) => {
                      if (res) setStatsOut(res)
                    })
                  }
                  className="ws-btn-primary px-3 py-1.5 text-xs"
                >
                  Run Statistical Significance Check
                </button>
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() =>
                    runAction('error analysis', () => runErrorAnalysis(evaluations[0].id, {})).then((res) => {
                      if (res) setErrorOut(res)
                    })
                  }
                  className="ws-btn-secondary px-3 py-1.5 text-xs"
                >
                  Run Failure &amp; Slice Error Analysis
                </button>
              </div>
              {statsOut && (
                <pre className="ws-scrollbar max-h-60 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                  {JSON.stringify(statsOut, null, 2)}
                </pre>
              )}
              {errorOut && (
                <pre className="ws-scrollbar max-h-60 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                  {JSON.stringify(errorOut, null, 2)}
                </pre>
              )}
            </div>
          )
        )}

        {activeTab === 'ablation' && (
          experiments.length === 0 ? (
            <EmptyState icon={FlaskConical} title="Create an experiment first" description="Ablation and robustness evaluations attach to an experiment or succeeded run." />
          ) : (
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() =>
                    runAction('ablation study', () =>
                      createAblationStudy(experiments[0].id, {
                        title: `Component Ablation — ${experiments[0].name}`,
                        target_component: activeMethodology?.component_descriptions?.[0] || 'primary_encoder',
                      }),
                    ).then((res) => {
                      if (res) setAblationOut(res)
                    })
                  }
                  className="ws-btn-primary px-3 py-1.5 text-xs"
                >
                  Create Ablation Study
                </button>
                {succeededRuns[0] && (
                  <button
                    type="button"
                    disabled={Boolean(busyAction)}
                    onClick={() =>
                      runAction('robustness eval', () =>
                        createRobustnessEvaluation(succeededRuns[0].id, {
                          perturbation_suite: ['gaussian_noise', 'speaker_shift'],
                        }),
                      ).then((res) => {
                        if (res) setRobustOut(res)
                      })
                    }
                    className="ws-btn-secondary px-3 py-1.5 text-xs"
                  >
                    Run Robustness Stress Suite
                  </button>
                )}
              </div>
              {ablationOut && (
                <pre className="ws-scrollbar max-h-48 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                  {JSON.stringify(ablationOut, null, 2)}
                </pre>
              )}
              {robustOut && (
                <pre className="ws-scrollbar max-h-48 overflow-auto rounded p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111' }}>
                  {JSON.stringify(robustOut, null, 2)}
                </pre>
              )}
            </div>
          )
        )}

        {activeTab === 'optimize' && (
          evaluations.length === 0 ? (
            <EmptyState icon={TrendingUp} title="Improvement ideas appear after your first evaluation" description="Evaluate a finished run, then the AI can suggest controlled improvements." />
          ) : (
            <div className="space-y-3 text-xs">
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  runAction('create proposal', () =>
                    createOptimizationProposal(evaluations[0].id, {
                      title: proposalTitle.trim(),
                      rationale: proposalRationale.trim(),
                      proposed_changes: { learning_rate: 0.0005 },
                    }),
                  ).then((res) => {
                    if (res) {
                      const prop = res.proposal || res
                      setProposals((prev) => [prop, ...prev])
                      setProposalTitle('')
                      setProposalRationale('')
                      setNotice?.('Recorded controlled optimization proposal.')
                    }
                  })
                }}
                className="ws-card-inset grid gap-2 p-3 @xl:grid-cols-3"
              >
                <input required value={proposalTitle} onChange={(e) => setProposalTitle(e.target.value)} placeholder="Proposal title" className="ws-input text-xs" />
                <input required value={proposalRationale} onChange={(e) => setProposalRationale(e.target.value)} placeholder="Evidence-backed rationale" className="ws-input text-xs" />
                <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-3 py-1.5 text-xs">Suggest an improvement</button>
              </form>
              {proposals.map((p) => (
                <div key={p.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3">
                  <div>
                    <span className="font-medium ws-title">{p.title}</span>
                    <p className="ws-muted">{p.rationale}</p>
                  </div>
                  <div className="flex gap-1.5">
                    <button type="button" onClick={() => runAction('approve proposal', () => approveOptimizationProposal(p.id, 'Approved'))} className="ws-btn-success !min-h-6 px-2 text-[11px]">Approve</button>
                    <button type="button" onClick={() => runAction('reject proposal', () => rejectOptimizationProposal(p.id, 'Deferred'))} className="ws-btn-danger !min-h-6 px-2 text-[11px]">Reject</button>
                  </div>
                </div>
              ))}
            </div>
          )
        )}
      </DevelopmentCard>

      {/* Final Workflow Completion Panel */}
      <DevelopmentCard
        title="Finish development"
        subtitle="When all steps are approved and you have at least one measured result, mark development complete and write your paper."
        actions={
          !readOnly && (
            <button
              type="button"
              disabled={!canCompleteWorkflow || Boolean(busyAction)}
              onClick={() =>
                runAction('complete development workflow', () =>
                  transitionDevelopmentStage(workspace.id, 'completed', 'All stages and evaluations verified by researcher'),
                ).then((res) => {
                  if (res) setNotice?.('Development workflow marked completed cleanly while preserving gap verified status.')
                })
              }
              className="ws-btn-success px-4 py-2 text-xs"
            >
              <Check size={13} /> Mark Development Completed
            </button>
          )
        }
      >
        <div className="flex flex-wrap items-center gap-3 text-xs">
          {workspace?.status === 'completed' ? (
            <span className="flex items-center gap-1.5 text-emerald-400">
              <CheckCircle2 size={14} /> Workspace completed cleanly and linked to Snapshot {snapMeta.snapshotVersion}.
            </span>
          ) : (
            <span className="ws-muted">
              {evaluations.length > 0
                ? 'Evaluation results recorded. Review metrics and click Mark Development Completed when satisfied.'
                : 'At least one measured evaluation record is required before completing the workflow.'}
            </span>
          )}
        </div>
      </DevelopmentCard>

      <ConfirmationDialog
        open={Boolean(pendingRunDispatch)}
        title="Start a run"
        message={`Launch sandboxed execution for "${pendingRunDispatch?.name}"? Runs are pinned to immutable code, dataset split, and environment configurations.`}
        confirmLabel="Dispatch Run"
        tone="primary"
        busy={Boolean(busyAction)}
        onClose={() => setPendingRunDispatch(null)}
        onConfirm={() => {
          const exp = pendingRunDispatch
          setPendingRunDispatch(null)
          if (!exp) return
          const dispatchPayload = buildExperimentRunDispatchPayload(exp, {
            approvedForExecution: true,
            gpuConfirmed: false,
            notes: '',
            executionOverrides: {},
          })
          runAction('dispatch run', () =>
            submitWorkspaceExperimentRun(workspace.id, exp.id, dispatchPayload),
          ).then((res) => {
            if (res) setNotice?.(`Dispatched sandboxed run for "${exp.name}".`)
          })
        }}
      />
    </div>
  )
}
