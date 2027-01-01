import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Code2,
  FileCode2,
  GitCompare,
  LoaderCircle,
  Play,
  RefreshCw,
  Save,
  ShieldCheck,
  Square,
  Terminal,
  Wrench,
  X,
} from 'lucide-react'
import {
  ApprovalPanel,
  ConfirmationDialog,
  DevelopmentCard,
  EmptyState,
  MetricCard,
  SectionPanel,
  StageHeader,
  StatusBadge,
  VersionHistory,
  DialogLayer,
} from '../ui/DevPrimitives'
import {
  approveWorkspaceCode,
  cancelExecutionJob,
  compareCodeVersions,
  generateWorkspaceCode,
  getExecutionCapabilities,
  listCodeFiles,
  listCodeVersions,
  listExecutionArtifacts,
  listExecutionLogs,
  proposeCodeRepair,
  readCodeFile,
  restoreCodeVersion,
  saveCodeFile,
  submitCodeExecution,
  validateCodeProject,
} from '../../../services/gapDevelopmentService'

const QUICK_TEST_ENTRY = 'src/evaluation/validate_runtime.py'

function runLabel(job) {
  return job.entry_point === QUICK_TEST_ENTRY ? 'Quick test on fake data' : 'Full run on your data'
}

// What a run's status means for the researcher, and what to do next.
// Full-run settings. Limits match the server's (epochs 1-200, batch size
// 1-2048, time limit up to 3600 s).
const RUN_LIMITS = {
  epochs: { min: 1, max: 200, fallback: 5 },
  minutes: { min: 1, max: 60, fallback: 5 },
  batchSize: { min: 1, max: 2048, fallback: 32 },
}

function clampSetting(value, { min, max, fallback }) {
  const n = Math.round(Number(value))
  if (!Number.isFinite(n) || n <= 0) return fallback
  return Math.min(max, Math.max(min, n))
}

function runExplanation(job) {
  const quick = job.entry_point === QUICK_TEST_ENTRY
  switch (job.status) {
    case 'queued': {
      const waitedMs = job.created_at ? Date.now() - new Date(job.created_at).getTime() : 0
      return waitedMs > 2 * 60 * 1000
        ? 'Still waiting to start after more than 2 minutes. The job runner is probably not running: check that Docker Desktop is open, then restart the backend. You can also cancel this run.'
        : 'Waiting to start. The page updates by itself.'
    }
    case 'preparing':
      return 'Setting up the run. The very first run downloads PyTorch, which can take a few minutes.'
    case 'running':
      return quick ? 'Running your model on fake data. Usually under a minute.' : 'Training on your data. This can take a while.'
    case 'cancelling':
      return 'Stopping…'
    case 'succeeded':
      return quick
        ? 'Passed: your code builds and runs end to end. Next: upload your dataset and lock the plan in step 5, then start a full run.'
        : 'Finished. Open “Logs & Artifacts” for its metrics and outputs, then go to step 7 to evaluate it.'
    case 'failed':
      return 'Your code stopped with an error. Open “Logs & Artifacts” to read it, then click “Regenerate code” or use “AI Repair Proposal”, approve the code and run the quick test again.'
    case 'timed_out':
      return 'Stopped because it reached its time limit. Raise “Time limit” or lower “Epochs” under “Full run on your data”, then start it again.'
    case 'cancelled':
      return 'Cancelled.'
    case 'worker_interrupted':
      return 'Interrupted because the backend restarted. Run it again.'
    default:
      return ''
  }
}

export default function Stage6Implementation({
  workspace,
  activeMethodology = null,
  approvedModels = [],
  codeProjects = [],
  executionJobs = [],
  readOnly = false,
  busyAction = '',
  runAction,
  refreshWorkspace,
  setNotice,
}) {
  const [selectedModelId, setSelectedModelId] = useState(
    () => workspace?.selected_model_design_id || approvedModels[0]?.id || '',
  )
  const [selectedCodeId, setSelectedCodeId] = useState(
    () => workspace?.selected_code_project_id || codeProjects[0]?.id || '',
  )
  const [taskType, setTaskType] = useState('auto')

  const activeCodeProject = useMemo(
    () => codeProjects.find((c) => c.id === selectedCodeId) || codeProjects[0] || null,
    [codeProjects, selectedCodeId],
  )

  const [files, setFiles] = useState([])
  const [openTabs, setOpenTabs] = useState([])
  const [activePath, setActivePath] = useState('')
  const [editorContent, setEditorContent] = useState('')
  const [savedContent, setSavedContent] = useState('')
  const [fileBusy, setFileBusy] = useState(false)

  const [versions, setVersions] = useState([])
  const [diffResult, setDiffResult] = useState(null)
  const [repairProposal, setRepairProposal] = useState(null)
  const [validationReport, setValidationReport] = useState(null)
  const [capabilities, setCapabilities] = useState(null)

  // Execution drawer state
  const [selectedJobId, setSelectedJobId] = useState('')
  const [jobLogs, setJobLogs] = useState([])
  const [jobArtifacts, setJobArtifacts] = useState([])
  const [gpuConfirmOpen, setGpuConfirmOpen] = useState(false)
  const [runSettings, setRunSettings] = useState({ epochs: 5, minutes: 5, batchSize: 32 })
  const fullRun = {
    epochs: clampSetting(runSettings.epochs, RUN_LIMITS.epochs),
    minutes: clampSetting(runSettings.minutes, RUN_LIMITS.minutes),
    batchSize: clampSetting(runSettings.batchSize, RUN_LIMITS.batchSize),
  }
  const updateRunSetting = (key) => (event) => setRunSettings((prev) => ({ ...prev, [key]: event.target.value }))

  const isDirty = activePath && editorContent !== savedContent

  const loadCodeProjectDetails = useCallback(async (cpId) => {
    if (!cpId) return
    setFileBusy(true)
    try {
      const [fileRes, verRes] = await Promise.all([
        listCodeFiles(cpId).catch(() => ({ files: [] })),
        listCodeVersions(cpId).catch(() => ({ items: [] })),
      ])
      const list = fileRes.files || fileRes.items || []
      setFiles(list)
      setVersions(verRes.items || verRes.versions || [])
      const firstPath = list[0]?.relative_path || list[0]?.path || ''
      if (firstPath) {
        const readRes = await readCodeFile(cpId, firstPath)
        const text = readRes?.content ?? ''
        setActivePath(firstPath)
        setOpenTabs((prev) => (prev.includes(firstPath) ? prev : [firstPath]))
        setEditorContent(text)
        setSavedContent(text)
      }
    } finally {
      setFileBusy(false)
    }
  }, [])

  useEffect(() => {
    const cpId = activeCodeProject?.id
    if (!cpId) return undefined
    let active = true
    Promise.resolve()
      .then(() => {
        if (active) return loadCodeProjectDetails(cpId)
        return undefined
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [activeCodeProject?.id, loadCodeProjectDetails])

  useEffect(() => {
    getExecutionCapabilities()
      .then((res) => setCapabilities(res))
      .catch(() => {})
  }, [])

  const openFileInEditor = async (path) => {
    if (!activeCodeProject?.id || !path) return
    setFileBusy(true)
    try {
      const res = await readCodeFile(activeCodeProject.id, path)
      const text = res?.content ?? ''
      setActivePath(path)
      setOpenTabs((prev) => (prev.includes(path) ? prev : [...prev, path]))
      setEditorContent(text)
      setSavedContent(text)
    } finally {
      setFileBusy(false)
    }
  }

  const handleSaveCurrentFile = async () => {
    if (!activeCodeProject?.id || !activePath) return
    const res = await runAction(`save file ${activePath}`, () =>
      saveCodeFile(activeCodeProject.id, activePath, editorContent, `Edited ${activePath}`),
    )
    if (res) {
      setSavedContent(editorContent)
      setNotice?.(`Saved changes to ${activePath}. Re-validate before execution.`)
    }
  }

  const loadJobTelemetry = async (jobId) => {
    setSelectedJobId(jobId)
    const [logsRes, artRes] = await Promise.all([
      listExecutionLogs(jobId, 0, 200).catch(() => ({ logs: [] })),
      listExecutionArtifacts(jobId).catch(() => ({ artifacts: [] })),
    ])
    setJobLogs(logsRes.logs || logsRes.items || [])
    setJobArtifacts(artRes.artifacts || artRes.items || [])
  }

  const projectJobs = useMemo(
    () =>
      activeCodeProject
        ? executionJobs.filter((j) => j.code_project_id === activeCodeProject.id)
        : executionJobs,
    [executionJobs, activeCodeProject],
  )

  const handleSubmitSandbox = (syntheticOnly = true, gpuConfirmed = false) => {
    if (!activeCodeProject) return
    if (!workspace.selected_environment_id) {
      setNotice?.('')
      return
    }
    const basePayload = {
      code_generation_version_id:
        workspace.selected_code_version_id ||
        activeCodeProject.latest_version_id ||
        activeCodeProject.versions?.[activeCodeProject.versions.length - 1]?.id,
      environment_id: workspace.selected_environment_id,
      entry_point: syntheticOnly ? 'src/evaluation/validate_runtime.py' : 'src/training/trainer.py',
      batch_size: syntheticOnly ? 4 : fullRun.batchSize,
      epoch_limit: syntheticOnly ? 1 : fullRun.epochs,
      timeout_seconds: syntheticOnly ? 90 : fullRun.minutes * 60,
      cpu_cores: 2.0,
      ram_mb: 2048,
      gpu_requested: !syntheticOnly && gpuConfirmed,
      gpu_confirmed: !syntheticOnly && gpuConfirmed,
      training_config: syntheticOnly
        ? { execution_type: 'synthetic', validate_forward_backward: false }
        : { execution_type: 'training' },
    }
    if (workspace.selected_architecture_version_id) {
      basePayload.architecture_version_id = workspace.selected_architecture_version_id
    }
    const payload = syntheticOnly
      ? basePayload
      : {
          ...basePayload,
          dataset_version_id: workspace.selected_dataset_version_id,
          dataset_split_id: workspace.selected_dataset_split_id,
        }
    runAction(syntheticOnly ? 'synthetic validation' : 'submit execution', () =>
      submitCodeExecution(activeCodeProject.id, payload),
    ).then((res) => {
      if (res) {
        const job = res.execution || res.job || res
        setNotice?.(
          syntheticOnly
            ? 'Quick test started. Its result appears under “Test-run in a sandbox” below; the page updates by itself.'
            : 'Full run started. Follow it under “Test-run in a sandbox” below; when it finishes, go to step 7 to evaluate it.',
        )
        refreshWorkspace?.()
        if (job?.id) loadJobTelemetry(job.id)
      }
    })
  }

  const lineCount = editorContent ? editorContent.split('\n').length : 1
  const valSummary = validationReport || activeCodeProject?.validation_report || {}

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={6}
        title="Code"
        description="The app writes the model code from your approved design. Read or edit it, test-run it safely in a sandbox, then approve it."
        status={
          activeCodeProject?.review_status === 'approved'
            ? 'approved'
            : codeProjects.length > 0
              ? 'in_progress'
              : 'not_started'
        }
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Code versions" value={codeProjects.length} />
            <MetricCard label="Files" value={files.length} />
            <MetricCard label="Test runs" value={projectJobs.length} />
          </div>
        }
      />

      {!approvedModels.length ? (
        <EmptyState
          icon={Code2}
          title="Approve a model design first"
          description="Go back to step 4 and approve a model design."
        />
      ) : (
        <>
          {!readOnly && (
            <DevelopmentCard
              title="Generate code"
              subtitle={`Methodology: ${activeMethodology?.title || 'Approved'} · Dataset Split: ${workspace.selected_dataset_split_id ? 'Bound' : 'Not yet bound (optional for synthetic checks)'}`}
              actions={
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={Boolean(busyAction)}
                    onClick={() =>
                      runAction('generate code', () =>
                        generateWorkspaceCode(workspace.id, {
                          model_design_id: selectedModelId || approvedModels[0].id,
                          dataset_split_id: workspace.selected_dataset_split_id || undefined,
                          ...(taskType !== 'auto' ? { task_type: taskType } : {}),
                        }),
                      ).then((res) => {
                        if (res?.code_project?.id) {
                          setSelectedCodeId(res.code_project.id)
                          setNotice?.(`Generated code project "${res.code_project.name}" (${res.code_project.framework}). Review and validate files below.`)
                        }
                      })
                    }
                    className="ws-btn-primary px-3.5 py-1.5 text-xs"
                  >
                    {busyAction === 'generate code' ? <LoaderCircle size={13} className="animate-spin" /> : <Code2 size={13} />}
                    {activeCodeProject ? 'Regenerate code' : 'Generate code'}
                  </button>
                </div>
              }
            >
              <div className="grid gap-3 @2xl:grid-cols-3">
                <label className="space-y-1">
                  <span className="ws-label">Approved Architecture</span>
                  <select
                    value={selectedModelId || approvedModels[0]?.id || ''}
                    onChange={(e) => setSelectedModelId(e.target.value)}
                    className="ws-select text-xs"
                  >
                    {approvedModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.model_name} ({m.framework} · {m.strategy || m.model_strategy})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Training Task Template</span>
                  <select
                    value={taskType}
                    onChange={(e) => setTaskType(e.target.value)}
                    className="ws-select text-xs"
                  >
                    <option value="auto">Auto / Tabular (Default)</option>
                    <option value="audio_classification">Audio Classification (Log-Mel CNN)</option>
                    <option value="speech_recognition">Speech Recognition (CTC BiGRU)</option>
                  </select>
                </label>
                {codeProjects.length > 0 && (
                  <label className="space-y-1">
                    <span className="ws-label">Code files</span>
                    <select
                      value={activeCodeProject?.id || ''}
                      onChange={(e) => setSelectedCodeId(e.target.value)}
                      className="ws-select text-xs"
                    >
                      {codeProjects.map((cp) => (
                        <option key={cp.id} value={cp.id}>
                          {cp.name} ({cp.framework} · {cp.review_status})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            </DevelopmentCard>
          )}

          {activeCodeProject && (
            <>
              {/* Interactive File Explorer + Line-Numbered Code Editor */}
              <DevelopmentCard
                title={`${activeCodeProject.name} (${activeCodeProject.framework})`}
                badge={
                  <div className="flex flex-wrap gap-1.5">
                    <StatusBadge status={activeCodeProject.review_status} />
                    <StatusBadge status={activeCodeProject.validation_status || 'pending'} label={`Static: ${activeCodeProject.validation_status || 'pending'}`} />
                  </div>
                }
                actions={
                  <div className="flex flex-wrap gap-1.5">
                    {!readOnly && (
                      <>
                        <button
                          type="button"
                          disabled={Boolean(busyAction)}
                          onClick={() =>
                            runAction('validate code', () => validateCodeProject(activeCodeProject.id)).then((res) => {
                              if (res) {
                                setValidationReport(res.validation_report || res)
                                refreshWorkspace?.()
                                setNotice?.(`Code validation finished: ${res.validation_status || res.status || 'checked'}.`)
                              }
                            })
                          }
                          className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]"
                        >
                          <ShieldCheck size={12} /> Validate Code
                        </button>
                        <button
                          type="button"
                          disabled={Boolean(busyAction)}
                          onClick={() =>
                            runAction('repair proposal', () => proposeCodeRepair(activeCodeProject.id)).then((res) => {
                              if (res) setRepairProposal(res)
                            })
                          }
                          className="ws-btn-ghost !min-h-7 px-2.5 text-[11px]"
                        >
                          <Wrench size={12} /> AI Repair Proposal
                        </button>
                      </>
                    )}
                  </div>
                }
              >
                <div className="grid gap-3 @4xl:grid-cols-4">
                  {/* File Explorer */}
                  <div
                    className="ws-card-inset flex flex-col overflow-hidden"
                    style={{ backgroundColor: '#141414' }}
                  >
                    <div className="border-b px-3 py-2 text-[11px] font-medium ws-muted" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                      Files ({files.length})
                    </div>
                    <div className="ws-scrollbar max-h-96 space-y-0.5 overflow-y-auto p-1.5">
                      {files.map((f) => {
                        const fpath = f.relative_path || f.path || f
                        const selected = fpath === activePath
                        return (
                          <button
                            key={fpath}
                            type="button"
                            onClick={() => openFileInEditor(fpath)}
                            className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left font-mono text-[11px] transition-colors"
                            style={{
                              backgroundColor: selected ? 'var(--ws-accent-soft)' : 'transparent',
                              color: selected ? '#e9d5ff' : 'var(--ws-text-secondary)',
                            }}
                          >
                            <FileCode2 size={12} className="shrink-0" />
                            <span className="truncate">{fpath}</span>
                          </button>
                        )
                      })}
                      {files.length === 0 && (
                        <p className="p-2 text-[11px] ws-subtle-text">No files returned.</p>
                      )}
                    </div>
                  </div>

                  {/* Code Editor Pane */}
                  <div className="flex flex-col overflow-hidden rounded-lg border @4xl:col-span-3" style={{ backgroundColor: '#111111', borderColor: 'var(--ws-border)' }}>
                    {/* Open Tabs Bar */}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b px-2.5 py-1.5" style={{ backgroundColor: '#191919', borderColor: 'var(--ws-border-subtle)' }}>
                      <div className="ws-scrollbar flex items-center gap-1 overflow-x-auto">
                        {openTabs.map((tab) => (
                          <button
                            key={tab}
                            type="button"
                            onClick={() => openFileInEditor(tab)}
                            className={`rounded px-2.5 py-1 font-mono text-[11px] ${tab === activePath ? 'bg-[#292929] text-neutral-100' : 'text-neutral-400 hover:text-neutral-200'}`}
                          >
                            {tab.split('/').pop()}
                            {tab === activePath && isDirty ? ' *' : ''}
                          </button>
                        ))}
                      </div>
                      {!readOnly && activePath && (
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] ws-subtle-text">{isDirty ? 'Unsaved edits' : 'Saved'}</span>
                          <button
                            type="button"
                            disabled={!isDirty || Boolean(busyAction)}
                            onClick={handleSaveCurrentFile}
                            className="ws-btn-primary !min-h-6 px-2.5 text-[11px]"
                          >
                            <Save size={11} /> Save File
                          </button>
                        </div>
                      )}
                    </div>

                    {fileBusy ? (
                      <div className="flex h-80 items-center justify-center text-xs ws-muted">
                        <LoaderCircle size={14} className="mr-2 animate-spin text-purple-400" /> Loading file...
                      </div>
                    ) : (
                      <div className="flex max-h-96 min-h-80 overflow-auto ws-scrollbar font-mono text-xs">
                        <div
                          aria-hidden="true"
                          className="select-none border-r px-2.5 py-3 text-right text-[11px] leading-5 ws-subtle-text"
                          style={{ borderColor: 'var(--ws-border-subtle)', backgroundColor: '#141414' }}
                        >
                          {Array.from({ length: lineCount }, (_, idx) => (
                            <div key={idx}>{idx + 1}</div>
                          ))}
                        </div>
                        <textarea
                          readOnly={readOnly}
                          value={editorContent}
                          onChange={(e) => setEditorContent(e.target.value)}
                          spellCheck={false}
                          className="min-h-80 flex-1 resize-none border-0 bg-transparent p-3 font-mono text-xs leading-5 text-neutral-100 focus:outline-none"
                        />
                      </div>
                    )}
                  </div>
                </div>

                {/* Validation Breakdown + Repair Proposal */}
                <div className="mt-4 grid gap-3 @xl:grid-cols-4 text-xs">
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Syntax Validation</div>
                    <div className="mt-1"><StatusBadge status={valSummary.syntax_valid === false ? 'failed' : activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Import Safety</div>
                    <div className="mt-1"><StatusBadge status={valSummary.imports_valid === false ? 'failed' : activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Sandbox safety rules</div>
                    <div className="mt-1"><StatusBadge status={valSummary.security_passed === false ? 'failed' : 'passed'} label={valSummary.security_passed === false ? 'Blocked' : 'Isolated'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Architecture Consistency</div>
                    <div className="mt-1"><StatusBadge status={activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                </div>

                {repairProposal && (
                  <SectionPanel title="Suggested fix from the AI" defaultOpen>
                    <div className="space-y-2 text-xs">
                      <pre className="ws-scrollbar max-h-48 overflow-auto font-mono text-[11px] ws-muted">
                        {JSON.stringify(repairProposal, null, 2)}
                      </pre>
                    </div>
                  </SectionPanel>
                )}

                {!readOnly && (
                  <div className="mt-4">
                    <ApprovalPanel
                      status={activeCodeProject.review_status}
                      approvedLabel="Code Approved for Sandboxed Execution"
                      pendingLabel="Approve validated source code before running in Phase 6 isolated containers"
                      busy={Boolean(busyAction)}
                      onApprove={() =>
                        runAction('approve code', () => approveWorkspaceCode(workspace.id, activeCodeProject.id)).then((res) => {
                          if (res) setNotice?.('Approved code project for sandboxed execution.')
                        })
                      }
                      approveText="Approve Code for Sandbox"
                    />
                  </div>
                )}
              </DevelopmentCard>

              {/* Version History & Diff */}
              <SectionPanel title={`Version History & Diff (${versions.length})`} defaultOpen={false}>
                <VersionHistory
                  versions={versions}
                  onCompare={(ver) => {
                    const target = versions.find((v) => v.id !== ver.id) || versions[0]
                    if (!target) return
                    runAction('compare code versions', () =>
                      compareCodeVersions(activeCodeProject.id, ver.id, target.id),
                    ).then((res) => {
                      if (res) setDiffResult(res)
                    })
                  }}
                  onRestore={
                    !readOnly
                      ? (ver) =>
                          runAction('restore code version', () =>
                            restoreCodeVersion(activeCodeProject.id, ver.id),
                          ).then((res) => {
                            if (res) {
                              loadCodeProjectDetails(activeCodeProject.id)
                              setNotice?.(`Restored code project version v${ver.version_number}.`)
                            }
                          })
                      : null
                  }
                />
              </SectionPanel>

              {/* Sandboxed Execution & Logs */}
              <DevelopmentCard
                title="Test-run in a sandbox"
                subtitle={`Your code runs only inside an isolated Docker container with no internet access${capabilities?.sandbox_enabled_in_config === false ? ' (disabled by server configuration)' : capabilities?.docker_available === false ? ' (Docker is not running on this computer, so nothing can run yet)' : ''}.`}
              >
                {capabilities?.sandbox_enabled_in_config === false && (
                  <div className="mb-4 rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                    Sandbox execution is currently disabled by configuration (<code>SANDBOX_EXECUTION_ENABLED=false</code>). New jobs cannot be launched until it is enabled on the backend host.
                  </div>
                )}
                {!readOnly && (() => {
                  const sandboxDisabled = capabilities?.sandbox_enabled_in_config === false
                  const approved = activeCodeProject.review_status === 'approved'
                  const hasComputer = Boolean(workspace.selected_environment_id)
                  const hasData = Boolean(workspace.selected_dataset_version_id && workspace.selected_dataset_split_id)
                  const quickBlocked = sandboxDisabled
                    ? 'Sandbox execution is disabled on the backend host.'
                    : !approved
                      ? 'Approve the code above first.'
                      : !hasComputer
                        ? 'Choose a computer in step 5 first.'
                        : ''
                  const fullBlocked = quickBlocked || (!hasData ? 'Upload your dataset, make a split and lock the plan in step 5 first.' : '')
                  return (
                    <div className="mb-4 grid gap-3 @2xl:grid-cols-2">
                      <div className="ws-card-inset flex flex-col p-3">
                        <p className="text-sm font-semibold ws-title">1. Quick test on fake data</p>
                        <p className="mt-1 flex-1 text-xs leading-5 ws-muted">
                          Builds your model and sends one batch of random data through it and back. Shows in about a minute whether the code runs at all. No dataset needed.
                        </p>
                        {quickBlocked && <p className="mt-2 text-xs" style={{ color: 'var(--ws-warning)' }}>{quickBlocked}</p>}
                        <button
                          type="button"
                          disabled={Boolean(quickBlocked) || Boolean(busyAction)}
                          onClick={() => handleSubmitSandbox(true, false)}
                          className="ws-btn-secondary mt-3 self-start px-3 py-1.5 text-xs"
                        >
                          <Play size={12} /> Run quick test
                        </button>
                      </div>
                      <div className="ws-card-inset flex flex-col p-3">
                        <p className="text-sm font-semibold ws-title">2. Full run on your data</p>
                        <p className="mt-1 flex-1 text-xs leading-5 ws-muted">
                          Trains the model on your locked dataset and split, and saves its logs, metrics and outputs. Do this after the quick test passes.
                        </p>
                        <fieldset className="mt-3 grid grid-cols-3 gap-2" disabled={Boolean(busyAction)}>
                          <legend className="sr-only">Full run settings</legend>
                          <label className="space-y-1">
                            <span className="ws-label" title="How many times the model goes through all of your training data.">Epochs</span>
                            <input
                              type="number"
                              inputMode="numeric"
                              aria-label="Epochs"
                              min={RUN_LIMITS.epochs.min}
                              max={RUN_LIMITS.epochs.max}
                              value={runSettings.epochs}
                              onChange={updateRunSetting('epochs')}
                              onBlur={() => setRunSettings((prev) => ({ ...prev, epochs: fullRun.epochs }))}
                              className="ws-input !min-h-8 w-full text-xs tabular-nums"
                            />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label" title="The run is stopped if it takes longer than this.">Time limit (min)</span>
                            <input
                              type="number"
                              inputMode="numeric"
                              aria-label="Time limit in minutes"
                              min={RUN_LIMITS.minutes.min}
                              max={RUN_LIMITS.minutes.max}
                              value={runSettings.minutes}
                              onChange={updateRunSetting('minutes')}
                              onBlur={() => setRunSettings((prev) => ({ ...prev, minutes: fullRun.minutes }))}
                              className="ws-input !min-h-8 w-full text-xs tabular-nums"
                            />
                          </label>
                          <label className="space-y-1">
                            <span className="ws-label" title="How many examples the model looks at in one step. Lower it if the run runs out of memory.">Batch size</span>
                            <input
                              type="number"
                              inputMode="numeric"
                              aria-label="Batch size"
                              min={RUN_LIMITS.batchSize.min}
                              max={RUN_LIMITS.batchSize.max}
                              value={runSettings.batchSize}
                              onChange={updateRunSetting('batchSize')}
                              onBlur={() => setRunSettings((prev) => ({ ...prev, batchSize: fullRun.batchSize }))}
                              className="ws-input !min-h-8 w-full text-xs tabular-nums"
                            />
                          </label>
                        </fieldset>
                        <p className="mt-1.5 text-[11px] leading-4 ws-subtle-text">
                          Epochs 1–200, time limit up to 60 minutes. If the time runs out first, the run stops and is marked “Timed out”.
                        </p>
                        {fullBlocked && <p className="mt-2 text-xs" style={{ color: 'var(--ws-warning)' }}>{fullBlocked}</p>}
                        <button
                          type="button"
                          disabled={Boolean(fullBlocked) || Boolean(busyAction)}
                          onClick={() => setGpuConfirmOpen(true)}
                          className="ws-btn-primary mt-3 self-start px-3 py-1.5 text-xs"
                        >
                          <Terminal size={12} /> Start full run
                        </button>
                      </div>
                    </div>
                  )
                })()}

                {projectJobs.length === 0 ? (
                  <EmptyState
                    icon={Terminal}
                    title="No test runs yet"
                    description="Start with the quick test. Its result and logs will appear here."
                  />
                ) : (
                  <div className="space-y-2.5">
                    {projectJobs.map((job) => (
                      <div key={job.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3 text-xs">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-semibold ws-title">{runLabel(job)}</span>
                            <StatusBadge status={job.status} />
                            {job.created_at && <span className="text-[11px] ws-subtle-text">{new Date(job.created_at).toLocaleString()}</span>}
                          </div>
                          <p className="mt-1 text-[11px] leading-5 ws-muted">{runExplanation(job)}</p>
                          {(job.error_summary || job.error_message) && job.status === 'failed' && (
                            <p className="mt-1 text-[11px] text-red-400">{job.error_summary || job.error_message}</p>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => loadJobTelemetry(job.id)}
                            className="ws-btn-secondary !min-h-6 px-2.5 text-[11px]"
                          >
                            Logs &amp; Artifacts
                          </button>
                          {!readOnly && ['pending', 'queued', 'preparing', 'running'].includes(job.status) && (
                            <button
                              type="button"
                              onClick={() =>
                                runAction(`cancel job ${job.id}`, () => cancelExecutionJob(job.id)).then(() => refreshWorkspace?.())
                              }
                              className="ws-btn-danger !min-h-6 px-2.5 text-[11px]"
                            >
                              <Square size={10} /> Cancel
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {selectedJobId && (
                  <div className="mt-4 grid gap-3 @4xl:grid-cols-2">
                    <div className="ws-card-inset p-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium ws-title">Sandbox Logs ({jobLogs.length})</span>
                        <button type="button" onClick={() => loadJobTelemetry(selectedJobId)} className="ws-btn-ghost !min-h-6 px-2 text-[11px]">
                          <RefreshCw size={11} /> Refresh
                        </button>
                      </div>
                      <pre
                        className="ws-scrollbar mt-2 max-h-48 overflow-auto rounded p-2.5 font-mono text-[11px] ws-muted"
                        style={{ backgroundColor: '#111111' }}
                      >
                        {jobLogs.length
                          ? jobLogs.map((l) => `[${l.stream || 'stdout'}] ${l.message || l.line || JSON.stringify(l)}`).join('\n')
                          : 'No log lines recorded yet.'}
                      </pre>
                    </div>
                    <div className="ws-card-inset p-3">
                      <span className="text-xs font-medium ws-title">Collected Artifacts ({jobArtifacts.length})</span>
                      <div className="mt-2 space-y-1 text-xs">
                        {jobArtifacts.length ? (
                          jobArtifacts.map((art, i) => (
                            <div key={art.id || i} className="flex items-center justify-between rounded border px-2.5 py-1.5 font-mono text-[11px]" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                              <span className="truncate ws-title">{art.relative_path || art.artifact_type || 'artifact'}</span>
                              <span className="ws-subtle-text">{art.size_bytes != null ? `${art.size_bytes} B` : ''}</span>
                            </div>
                          ))
                        ) : (
                          <p className="text-[11px] ws-subtle-text">No artifacts emitted by this execution yet.</p>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </DevelopmentCard>
            </>
          )}
        </>
      )}

      {diffResult && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <div className="ws-modal max-h-[85vh] w-full max-w-3xl overflow-y-auto p-5 ws-scrollbar">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                  <GitCompare size={14} /> Version Diff Comparison
                </h3>
                <button type="button" onClick={() => setDiffResult(null)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
              </div>
              <pre className="ws-scrollbar mt-3 max-h-96 overflow-auto rounded border p-3 font-mono text-[11px] ws-muted" style={{ backgroundColor: '#111111', borderColor: 'var(--ws-border-subtle)' }}>
                {JSON.stringify(diffResult, null, 2)}
              </pre>
            </div>
          </div>
        </DialogLayer>
      )}

      <ConfirmationDialog
        open={gpuConfirmOpen}
        title="Start the full run?"
        message={`Your approved code trains on your locked dataset split for up to ${fullRun.epochs} epoch${fullRun.epochs === 1 ? '' : 's'} (batch size ${fullRun.batchSize}), inside an isolated container with no internet. It is stopped after ${fullRun.minutes} minute${fullRun.minutes === 1 ? '' : 's'} if it has not finished.`}
        confirmLabel="Start full run"
        tone="primary"
        busy={Boolean(busyAction)}
        onClose={() => setGpuConfirmOpen(false)}
        onConfirm={() => {
          setGpuConfirmOpen(false)
          handleSubmitSandbox(false, false)
        }}
      />
    </div>
  )
}
