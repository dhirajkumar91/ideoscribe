import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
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
    const payload = {
      code_generation_version_id:
        workspace.selected_code_version_id ||
        activeCodeProject.latest_version_id ||
        activeCodeProject.versions?.[activeCodeProject.versions.length - 1]?.id,
      architecture_version_id: workspace.selected_architecture_version_id || undefined,
      dataset_version_id: syntheticOnly ? undefined : workspace.selected_dataset_version_id || undefined,
      dataset_split_id: syntheticOnly ? undefined : workspace.selected_dataset_split_id || undefined,
      environment_id: workspace.selected_environment_id,
      entry_point: syntheticOnly ? 'src/evaluation/validate_runtime.py' : 'src/training/trainer.py',
      batch_size: syntheticOnly ? 4 : 32,
      epoch_limit: syntheticOnly ? 1 : 5,
      timeout_seconds: syntheticOnly ? 90 : 300,
      cpu_cores: 2.0,
      ram_mb: 2048,
      gpu_requested: !syntheticOnly && gpuConfirmed,
      gpu_confirmed: !syntheticOnly && gpuConfirmed,
      training_config: syntheticOnly
        ? { execution_type: 'synthetic', validate_forward_backward: true }
        : { execution_type: 'training' },
    }
    runAction(syntheticOnly ? 'synthetic validation' : 'submit execution', () =>
      submitCodeExecution(activeCodeProject.id, payload),
    ).then((res) => {
      if (res) {
        const job = res.execution || res.job || res
        setNotice?.(
          syntheticOnly
            ? `Submitted synthetic sandbox validation job (${job?.id?.slice(0, 8) || 'queued'}).`
            : `Submitted isolated sandbox execution job (${job?.id?.slice(0, 8) || 'queued'}).`,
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
        title="Code Generation & Implementation Workspace"
        description="Generate framework-specific PyTorch/TensorFlow/JAX modules from your approved architecture, inspect & edit source files, compare versions, and validate inside isolated sandbox containers."
        status={
          activeCodeProject?.review_status === 'approved'
            ? 'approved'
            : codeProjects.length > 0
              ? 'in_progress'
              : 'not_started'
        }
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Code Projects" value={codeProjects.length} />
            <MetricCard label="Files" value={files.length} />
            <MetricCard label="Sandbox Jobs" value={projectJobs.length} />
          </div>
        }
      />

      {!approvedModels.length ? (
        <EmptyState
          icon={Code2}
          title="Stage 6 requires an approved Model Architecture"
          description="Approve a model architecture specification in Stage 4 to generate editable framework code."
        />
      ) : (
        <>
          {!readOnly && (
            <DevelopmentCard
              title="Code Generation Controls"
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
                    {activeCodeProject ? 'Regenerate Code Project' : 'Generate Code from Approved Architecture'}
                  </button>
                </div>
              }
            >
              <div className="grid gap-3 md:grid-cols-2">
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
                {codeProjects.length > 0 && (
                  <label className="space-y-1">
                    <span className="ws-label">Active Code Workspace</span>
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
                <div className="grid gap-3 lg:grid-cols-4">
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
                  <div className="flex flex-col overflow-hidden rounded-lg border lg:col-span-3" style={{ backgroundColor: '#111111', borderColor: 'var(--ws-border)' }}>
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
                <div className="mt-4 grid gap-3 sm:grid-cols-4 text-xs">
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Syntax Validation</div>
                    <div className="mt-1"><StatusBadge status={valSummary.syntax_valid === false ? 'failed' : activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Import Safety</div>
                    <div className="mt-1"><StatusBadge status={valSummary.imports_valid === false ? 'failed' : activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Sandbox Security Policy</div>
                    <div className="mt-1"><StatusBadge status={valSummary.security_passed === false ? 'failed' : 'passed'} label={valSummary.security_passed === false ? 'Blocked' : 'Isolated'} /></div>
                  </div>
                  <div className="ws-card-inset p-2.5">
                    <div className="text-[10px] ws-muted">Architecture Consistency</div>
                    <div className="mt-1"><StatusBadge status={activeCodeProject.validation_status || 'pending'} /></div>
                  </div>
                </div>

                {repairProposal && (
                  <SectionPanel title="AI Repair Proposal" defaultOpen>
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
                title="Sandboxed Execution & Synthetic Runtime Checks"
                subtitle={`Generated code executes exclusively inside non-root network-isolated containers${capabilities?.docker_available === false ? ' (Docker runtime currently unavailable on host)' : ''}.`}
                actions={
                  !readOnly && (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={activeCodeProject.review_status !== 'approved' || !workspace.selected_environment_id || Boolean(busyAction)}
                        onClick={() => handleSubmitSandbox(true, false)}
                        className="ws-btn-secondary px-3 py-1.5 text-xs"
                        title={!workspace.selected_environment_id ? 'Bind an environment in Stage 5 first' : 'Run lightweight synthetic forward/backward pass'}
                      >
                        <Play size={12} /> Run Synthetic Validation
                      </button>
                      <button
                        type="button"
                        disabled={activeCodeProject.review_status !== 'approved' || !workspace.selected_environment_id || Boolean(busyAction)}
                        onClick={() => setGpuConfirmOpen(true)}
                        className="ws-btn-primary px-3 py-1.5 text-xs"
                      >
                        <Terminal size={12} /> Submit Sandboxed Execution
                      </button>
                    </div>
                  )
                }
              >
                {activeCodeProject.review_status !== 'approved' && (
                  <p className="mb-3 flex items-center gap-1.5 text-xs text-amber-400">
                    <AlertTriangle size={13} /> Approve code above before submitting sandbox execution jobs.
                  </p>
                )}

                {projectJobs.length === 0 ? (
                  <EmptyState
                    icon={Terminal}
                    title="No sandbox execution jobs submitted yet"
                    description="Approve the generated code above and select an environment in Stage 5 to launch synthetic validation or training inside a sandbox."
                  />
                ) : (
                  <div className="space-y-2.5">
                    {projectJobs.map((job) => (
                      <div key={job.id} className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3 text-xs">
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-[11px] ws-title">{job.entry_point || 'trainer.py'}</span>
                            <StatusBadge status={job.status} />
                            <span className="text-[11px] ws-subtle-text">{job.execution_type}</span>
                          </div>
                          {job.error_message && <p className="mt-1 text-[11px] text-red-400">{job.error_message}</p>}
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
                  <div className="mt-4 grid gap-3 lg:grid-cols-2">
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
      )}

      <ConfirmationDialog
        open={gpuConfirmOpen}
        title="Confirm Sandboxed Model Execution"
        message="This dispatches your approved code project against your selected dataset split and environment inside an isolated non-root sandbox container."
        confirmLabel="Launch Sandboxed Execution"
        tone="primary"
        busy={Boolean(busyAction)}
        onClose={() => setGpuConfirmOpen(false)}
        onConfirm={() => {
          setGpuConfirmOpen(false)
          handleSubmitSandbox(false, true)
        }}
      />
    </div>
  )
}
