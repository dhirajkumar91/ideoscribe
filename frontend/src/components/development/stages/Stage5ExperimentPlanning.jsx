import { useEffect, useMemo, useState } from 'react'
import {
  Check,
  CheckCircle2,
  Cpu,
  Database,
  HardDrive,
  LoaderCircle,
  Plus,
  RefreshCw,
  Scissors,
  Server,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react'
import {
  DevelopmentCard,
  EmptyState,
  MetadataRow,
  MetricCard,
  SectionPanel,
  StageHeader,
  StatusBadge,
  DialogLayer,
} from '../ui/DevPrimitives'
import {
  approveDatasetSplit,
  createDatasetSplit,
  createEnvironmentRecord,
  detectEnvironment,
  getDatasetInspection,
  inspectDataset,
  saveWorkspaceExperimentPlan,
  uploadProjectDataset,
  validateDatasetVersion,
  validateEnvironment,
} from '../../../services/gapDevelopmentService'

function formatBytes(bytes) {
  const num = Number(bytes || 0)
  if (!Number.isFinite(num) || num <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let idx = 0
  let v = num
  while (v >= 1024 && idx < units.length - 1) {
    v /= 1024
    idx += 1
  }
  return `${v.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`
}

export default function Stage5ExperimentPlanning({
  projectId,
  workspace,
  approvedHypotheses = [],
  approvedSolutions = [],
  activeMethodology = null,
  approvedModels = [],
  datasets = [],
  environments = [],
  readOnly = false,
  busyAction = '',
  runAction,
  setNotice,
}) {
  const [planDatasetId, setPlanDatasetId] = useState('')
  const [planVersionId, setPlanVersionId] = useState('')
  const [planSplitId, setPlanSplitId] = useState('')
  const [planEnvId, setPlanEnvId] = useState('')

  // Dataset upload modal state
  const [uploadOpen, setUploadOpen] = useState(false)
  const [dsFile, setDsFile] = useState(null)
  const [dsName, setDsName] = useState('')
  const [dsDesc, setDsDesc] = useState('')
  const [dsDomain, setDsDomain] = useState('speech')
  const [dsTargetCol, setDsTargetCol] = useState('')

  // Inspection report cache for selected dataset
  const [inspectionReport, setInspectionReport] = useState(null)

  // Split creator state
  const [splitFormOpen, setSplitFormOpen] = useState(false)
  const [splitName, setSplitName] = useState('speaker_disjoint_v1')
  const [splitStrategy, setSplitStrategy] = useState('group')
  const [trainPct, setTrainPct] = useState(70)
  const [valPct, setValPct] = useState(15)
  const [testPct, setTestPct] = useState(15)
  const [splitGroupCol, setSplitGroupCol] = useState('speaker_id')
  const [splitStratCol, setSplitStratCol] = useState('')
  const [splitSeed, setSplitSeed] = useState(42)

  // Environment detect / create modal
  const [envModalOpen, setEnvModalOpen] = useState(false)
  const [envMode, setEnvMode] = useState('detect')
  const [envName, setEnvName] = useState('Local Research Workstation')
  const [envFramework, setEnvFramework] = useState(() => approvedModels[0]?.framework || 'pytorch')
  const [envDevice, setEnvDevice] = useState('cpu')
  const [detectedSnapshot, setDetectedSnapshot] = useState(null)

  const selectedDataset = useMemo(() => {
    if (planDatasetId) {
      const exact = datasets.find((d) => d.id === planDatasetId)
      if (exact) return exact
    }
    if (planVersionId) {
      const byV = datasets.find((d) => (d.versions || []).some((v) => v.id === planVersionId))
      if (byV) return byV
    }
    if (workspace?.selected_dataset_version_id) {
      const byWs = datasets.find((d) =>
        (d.versions || []).some((v) => v.id === workspace.selected_dataset_version_id),
      )
      if (byWs) return byWs
    }
    return datasets[0] || null
  }, [datasets, planDatasetId, planVersionId, workspace])

  const selectedVersion = useMemo(() => {
    const vList = selectedDataset?.versions || []
    const targetId = planVersionId || workspace?.selected_dataset_version_id
    if (targetId) {
      const found = vList.find((v) => v.id === targetId)
      if (found) return found
    }
    return vList[0] || null
  }, [selectedDataset, planVersionId, workspace])

  const versionSplits = useMemo(
    () => (selectedDataset?.splits || []).filter((s) => !selectedVersion || s.version_id === selectedVersion.id),
    [selectedDataset, selectedVersion],
  )
  const selectedSplit = useMemo(() => {
    const targetSplit = planSplitId || workspace?.selected_dataset_split_id
    return versionSplits.find((s) => s.id === targetSplit) || null
  }, [versionSplits, planSplitId, workspace])
  const selectedEnv = useMemo(() => {
    const targetEnv = planEnvId || workspace?.selected_environment_id
    if (targetEnv) {
      const found = environments.find((e) => e.id === targetEnv)
      if (found) return found
    }
    return environments[0] || null
  }, [environments, planEnvId, workspace])

  useEffect(() => {
    if (!selectedDataset?.id) return undefined
    let active = true
    getDatasetInspection(selectedDataset.id)
      .then((res) => {
        if (active) setInspectionReport(res?.inspection_report || res || null)
      })
      .catch(() => {
        if (active) setInspectionReport(null)
      })
    return () => {
      active = false
    }
  }, [selectedDataset?.id])

  const ratioTotal = Number(trainPct) + Number(valPct) + Number(testPct)
  const envStatus = selectedEnv?.validation_status || 'pending'
  const envValid = Boolean(
    selectedEnv && (envStatus === 'valid' || envStatus === 'valid_with_warnings'),
  )
  const splitApproved = Boolean(selectedSplit && selectedSplit.status === 'approved')
  const planReadyToLock = Boolean(
    approvedModels.length > 0 &&
      selectedVersion?.id &&
      selectedSplit?.id &&
      splitApproved &&
      selectedSplit.leakage_check_passed &&
      selectedEnv?.id &&
      envValid,
  )

  const handleUploadDataset = (e) => {
    e.preventDefault()
    if (!dsFile) return
    const fd = new FormData()
    fd.append('file', dsFile)
    if (dsName.trim()) fd.append('name', dsName.trim())
    if (dsDesc.trim()) fd.append('description', dsDesc.trim())
    fd.append('domain_id', dsDomain)
    if (dsTargetCol.trim()) fd.append('target_column', dsTargetCol.trim())

    runAction('upload dataset', () => uploadProjectDataset(projectId, fd)).then((res) => {
      if (res) {
        if (res.dataset?.id) setPlanDatasetId(res.dataset.id)
        if (res.version?.id) setPlanVersionId(res.version.id)
        setInspectionReport(res.inspection_report || null)
        setDsFile(null)
        setDsName('')
        setDsDesc('')
        setUploadOpen(false)
        setNotice?.(`Uploaded immutable dataset "${res.dataset?.name || 'dataset'}" (v${res.version?.version_number || 1}).`)
      }
    })
  }

  const handleCreateSplit = (e) => {
    e.preventDefault()
    if (!selectedVersion?.id || ratioTotal !== 100) return
    runAction('create split', () =>
      createDatasetSplit(selectedVersion.id, {
        name: splitName.trim() || 'split_v1',
        strategy: splitStrategy,
        random_seed: Number(splitSeed) || 42,
        split_ratios: {
          train: Number(trainPct) / 100,
          validation: Number(valPct) / 100,
          test: Number(testPct) / 100,
        },
        ...(splitGroupCol.trim() ? { grouping_column: splitGroupCol.trim() } : {}),
        ...(splitStratCol.trim() ? { stratification_column: splitStratCol.trim() } : {}),
      }),
    ).then((res) => {
      if (res) {
        const sp = res.split || res
        if (sp?.id) setPlanSplitId(sp.id)
        setSplitFormOpen(false)
        setNotice?.(`Created split "${sp?.name || splitName}". Approve the split after verifying leakage checks.`)
      }
    })
  }

  const handleDetectOrCreateEnv = (e) => {
    e.preventDefault()
    if (envMode === 'detect') {
      runAction('detect environment', () =>
        detectEnvironment({
          project_id: projectId,
          requested_framework: envFramework,
          requested_device: envDevice,
        }),
      ).then((res) => {
        if (res) {
          setDetectedSnapshot(res)
          setNotice?.('Inspected local hardware, Python interpreter, frameworks, and storage paths.')
        }
      })
      return
    }
    runAction('create environment', () =>
      createEnvironmentRecord({
        environment_name: envName.trim(),
        project_id: projectId,
        framework: envFramework,
        compute_provider: 'local',
        device_type: envDevice,
      }),
    ).then((res) => {
      if (res) {
        const envObj = res.environment || res
        if (envObj?.id) setPlanEnvId(envObj.id)
        setEnvModalOpen(false)
        setNotice?.(`Registered environment "${envObj?.environment_name || envName}". Validate it before locking plan.`)
      }
    })
  }

  const activeInspection =
    inspectionReport && (!inspectionReport.dataset_id || inspectionReport.dataset_id === selectedDataset?.id)
      ? inspectionReport
      : null
  const measuredFacts = activeInspection?.measured_facts || {}

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={5}
        title="Data and computer"
        description="Upload your dataset, split it into training, validation and test sets with no overlap, and choose the computer that will run the experiments."
        status={workspace?.stage_statuses?.experiment_planning || 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Datasets" value={datasets.length} />
            <MetricCard label="Environments" value={environments.length} />
          </div>
        }
      />

      {!approvedModels.length ? (
        <EmptyState
          icon={Database}
          title="Approve a model design first"
          description="Go back to step 4 and approve a model design."
        />
      ) : (
        <>
          <div className="grid gap-4 @4xl:grid-cols-2">
            {/* Panel 1: Dataset Selection */}
            <DevelopmentCard
              title="1. Your dataset"
              subtitle="Choose a dataset or upload one."
              actions={
                !readOnly && (
                  <button type="button" onClick={() => setUploadOpen(true)} className="ws-btn-primary !min-h-7 px-2.5 text-[11px]">
                    <Upload size={12} /> Upload Dataset
                  </button>
                )
              }
            >
              {datasets.length === 0 ? (
                <EmptyState
                  icon={Database}
                  title="No datasets uploaded for this project"
                  description="Upload CSV, TSV, JSON, JSONL, TXT, Parquet, WAV, image or ZIP files. The app inspects them and saves a fixed copy."
                  action={
                    !readOnly && (
                      <button type="button" onClick={() => setUploadOpen(true)} className="ws-btn-primary px-3.5 py-1.5 text-xs">
                        <Upload size={13} /> Upload Project Dataset
                      </button>
                    )
                  }
                />
              ) : (
                <div className="space-y-3 text-xs">
                  <div className="grid gap-2 @xl:grid-cols-2">
                    <label className="space-y-1">
                      <span className="ws-label">Project Dataset</span>
                      <select
                        value={selectedDataset?.id || ''}
                        onChange={(e) => {
                          const ds = datasets.find((d) => d.id === e.target.value)
                          setPlanDatasetId(e.target.value)
                          setPlanVersionId(ds?.versions?.[0]?.id || '')
                          setPlanSplitId('')
                        }}
                        className="ws-select text-xs"
                      >
                        {datasets.map((ds) => (
                          <option key={ds.id} value={ds.id}>
                            {ds.name} ({ds.domain_id || 'general'})
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Fixed copy</span>
                      <select
                        value={selectedVersion?.id || ''}
                        onChange={(e) => {
                          setPlanVersionId(e.target.value)
                          setPlanSplitId('')
                        }}
                        className="ws-select text-xs"
                      >
                        {(selectedDataset?.versions || []).map((v) => (
                          <option key={v.id} value={v.id}>
                            v{v.version_number} · {v.filename} ({formatBytes(v.size_bytes)})
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  {selectedVersion && (
                    <div className="ws-card-inset space-y-2 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-[11px] ws-title">
                          Version v{selectedVersion.version_number} · SHA256 {selectedVersion.sha256?.slice(0, 10)}...
                        </span>
                        <div className="flex items-center gap-1.5">
                          <StatusBadge status={activeInspection?.validation_status || selectedVersion.status} />
                          {!readOnly && (
                            <>
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() =>
                                  runAction('inspect dataset', () =>
                                    inspectDataset(selectedDataset.id, {
                                      version_id: selectedVersion.id,
                                      domain_id: selectedDataset.domain_id || 'general',
                                    }),
                                  ).then((res) => {
                                    if (res) {
                                      setInspectionReport(res.inspection_report || res)
                                      setNotice?.('Dataset inspection updated.')
                                    }
                                  })
                                }
                                className="ws-btn-ghost !min-h-6 px-2 text-[11px]"
                              >
                                Inspect
                              </button>
                              <button
                                type="button"
                                disabled={Boolean(busyAction)}
                                onClick={() =>
                                  runAction('validate dataset', () => validateDatasetVersion(selectedVersion.id)).then((res) => {
                                    if (res) setNotice?.(`Dataset validation status: ${res.validation_status || 'completed'}.`)
                                  })
                                }
                                className="ws-btn-ghost !min-h-6 px-2 text-[11px]"
                              >
                                Validate
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                      {Object.keys(measuredFacts).length > 0 ? (
                        <div className="grid grid-cols-2 gap-2 pt-1 text-[11px] @xl:grid-cols-3">
                          {measuredFacts.row_count != null && <div><span className="ws-muted">Rows:</span> <strong className="tabular-nums ws-title">{measuredFacts.row_count}</strong></div>}
                          {measuredFacts.column_count != null && <div><span className="ws-muted">Cols:</span> <strong className="tabular-nums ws-title">{measuredFacts.column_count}</strong></div>}
                          {measuredFacts.file_count != null && <div><span className="ws-muted">Files:</span> <strong className="tabular-nums ws-title">{measuredFacts.file_count}</strong></div>}
                          {measuredFacts.modality && <div><span className="ws-muted">Modality:</span> <strong className="ws-title">{measuredFacts.modality}</strong></div>}
                        </div>
                      ) : (
                        <p className="text-[11px] ws-subtle-text">Run Inspect to inspect rows, columns, modality, and quality.</p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </DevelopmentCard>

            {/* Panel 2: Dataset Splitting */}
            <DevelopmentCard
              title="2. Split into train / validation / test"
              subtitle="Make sure the same item (or speaker) never appears in more than one set."
              actions={
                !readOnly && selectedVersion && (
                  <button
                    type="button"
                    onClick={() => setSplitFormOpen((v) => !v)}
                    className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]"
                  >
                    <Scissors size={12} /> {splitFormOpen ? 'Cancel Split' : 'New Split'}
                  </button>
                )
              }
            >
              {!selectedVersion ? (
                <EmptyState
                  icon={Scissors}
                  title="Choose or upload a dataset first"
                  description="Splits are tied to a fixed copy of your data, so results can be repeated."
                />
              ) : (
                <div className="space-y-3 text-xs">
                  {splitFormOpen && (
                    <form onSubmit={handleCreateSplit} className="ws-card-inset space-y-3 p-3">
                      <div className="grid gap-2 @xl:grid-cols-2">
                        <label className="space-y-1">
                          <span className="ws-label">Split Name *</span>
                          <input required value={splitName} onChange={(e) => setSplitName(e.target.value)} className="ws-input !min-h-8 text-xs" />
                        </label>
                        <label className="space-y-1">
                          <span className="ws-label">Strategy</span>
                          <select value={splitStrategy} onChange={(e) => setSplitStrategy(e.target.value)} className="ws-select !min-h-8 text-xs">
                            <option value="group">Keep groups/speakers apart</option>
                            <option value="stratified">Stratified</option>
                            <option value="random">Random</option>
                            <option value="time">Temporal / Time-Ordered</option>
                          </select>
                        </label>
                      </div>
                      <div className="grid grid-cols-3 gap-2">
                        <label className="space-y-1">
                          <span className="ws-label">Train %</span>
                          <input type="number" min={10} max={90} value={trainPct} onChange={(e) => setTrainPct(Number(e.target.value))} className="ws-input !min-h-8 text-xs tabular-nums" />
                        </label>
                        <label className="space-y-1">
                          <span className="ws-label">Val %</span>
                          <input type="number" min={5} max={50} value={valPct} onChange={(e) => setValPct(Number(e.target.value))} className="ws-input !min-h-8 text-xs tabular-nums" />
                        </label>
                        <label className="space-y-1">
                          <span className="ws-label">Test %</span>
                          <input type="number" min={5} max={50} value={testPct} onChange={(e) => setTestPct(Number(e.target.value))} className="ws-input !min-h-8 text-xs tabular-nums" />
                        </label>
                      </div>
                      {ratioTotal !== 100 && (
                        <p className="text-[11px] text-red-400">Split percentages must sum to 100% (currently {ratioTotal}%).</p>
                      )}
                      <div className="grid gap-2 @xl:grid-cols-3">
                        {splitStrategy === 'group' && (
                          <label className="space-y-1">
                            <span className="ws-label">Group / Speaker Column</span>
                            <input value={splitGroupCol} onChange={(e) => setSplitGroupCol(e.target.value)} className="ws-input !min-h-8 text-xs" placeholder="speaker_id" />
                          </label>
                        )}
                        {splitStrategy === 'stratified' && (
                          <label className="space-y-1">
                            <span className="ws-label">Label Column</span>
                            <input value={splitStratCol} onChange={(e) => setSplitStratCol(e.target.value)} className="ws-input !min-h-8 text-xs" placeholder="label" />
                          </label>
                        )}
                        <label className="space-y-1">
                          <span className="ws-label">Random Seed</span>
                          <input type="number" value={splitSeed} onChange={(e) => setSplitSeed(e.target.value)} className="ws-input !min-h-8 text-xs tabular-nums" />
                        </label>
                      </div>
                      <div className="flex justify-end">
                        <button type="submit" disabled={ratioTotal !== 100 || Boolean(busyAction)} className="ws-btn-primary px-3 py-1.5 text-xs">
                          <Plus size={12} /> Create Split
                        </button>
                      </div>
                    </form>
                  )}

                  {versionSplits.length === 0 ? (
                    <p className="ws-subtle-text">No splits defined for this dataset version yet. Click New Split above.</p>
                  ) : (
                    <div className="space-y-2">
                      {versionSplits.map((sp) => {
                        const isSelected = sp.id === selectedSplit?.id
                        return (
                          <div
                            key={sp.id}
                            className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-2.5"
                            style={isSelected ? { borderColor: 'var(--ws-accent)' } : undefined}
                          >
                            <div>
                              <div className="flex items-center gap-2">
                                <span className="font-medium ws-title">{sp.name}</span>
                                <StatusBadge status={sp.leakage_check_passed ? 'passed' : 'failed'} label={sp.leakage_check_passed ? 'Leakage Clear' : 'Leakage Risk'} />
                                <StatusBadge status={sp.status} />
                              </div>
                              <p className="mt-0.5 font-mono text-[10px] ws-muted">
                                {sp.strategy} · seed {sp.random_seed}
                                {sp.grouping_column ? ` · group=${sp.grouping_column}` : ''}
                                {sp.record_counts && Object.keys(sp.record_counts).length
                                  ? ` · counts=${JSON.stringify(sp.record_counts)}`
                                  : ''}
                              </p>
                            </div>
                            <div className="flex items-center gap-1.5">
                              {!readOnly && sp.status !== 'approved' && (
                                <button
                                  type="button"
                                  disabled={Boolean(busyAction)}
                                  onClick={() =>
                                    runAction('approve split', () => approveDatasetSplit(sp.id)).then((res) => {
                                      if (res) {
                                        setPlanSplitId(sp.id)
                                        setNotice?.(`Approved dataset split "${sp.name}".`)
                                      }
                                    })
                                  }
                                  className="ws-btn-success !min-h-6 px-2 text-[11px]"
                                >
                                  Approve Split
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={() => setPlanSplitId(sp.id)}
                                className={`${isSelected ? 'ws-btn-primary' : 'ws-btn-secondary'} !min-h-6 px-2.5 text-[11px]`}
                              >
                                {isSelected ? 'Selected' : 'Select'}
                              </button>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              )}
            </DevelopmentCard>
          </div>

          {/* Panel 3: Environment Selection */}
          <DevelopmentCard
            title="3. The computer that runs it"
            subtitle="Checks this computer’s hardware, Python, frameworks and GPU."
            actions={
              !readOnly && (
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setEnvMode('detect')
                      setEnvModalOpen(true)
                    }}
                    className="ws-btn-secondary !min-h-7 px-2.5 text-[11px]"
                  >
                    <RefreshCw size={12} /> Detect Environment
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEnvMode('create')
                      setEnvModalOpen(true)
                    }}
                    className="ws-btn-primary !min-h-7 px-2.5 text-[11px]"
                  >
                    <Plus size={12} /> Register Environment
                  </button>
                </div>
              )
            }
          >
            {environments.length === 0 ? (
              <EmptyState
                icon={Server}
                title="No computer set up yet"
                description="Click “Detect environment” to check this computer and save it for your experiments."
                action={
                  !readOnly && (
                    <button
                      type="button"
                      onClick={() => {
                        setEnvMode('create')
                        setEnvModalOpen(true)
                      }}
                      className="ws-btn-primary px-3.5 py-1.5 text-xs"
                    >
                      <Plus size={13} /> Register Local Environment
                    </button>
                  )
                }
              />
            ) : (
              <div className="grid gap-3 @2xl:grid-cols-2">
                {environments.map((env) => {
                  const isSel = env.id === selectedEnv?.id
                  const cfg = env.environment_config || {}
                  const machine = cfg.machine || cfg.system || {}
                  const gpu = cfg.gpu || {}
                  return (
                    <div
                      key={env.id}
                      className="ws-card-inset space-y-2.5 p-3.5 text-xs"
                      style={isSel ? { borderColor: 'var(--ws-accent)' } : undefined}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Cpu size={13} className="text-purple-400" />
                          <span className="font-medium ws-title">{env.environment_name}</span>
                        </div>
                        <StatusBadge status={env.validation_status || 'pending'} />
                      </div>
                      <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                        <MetadataRow label="OS" value={env.operating_system || machine.os || 'host'} />
                        <MetadataRow label="Framework" value={`${env.framework || 'any'} ${env.framework_version || ''}`.trim()} />
                        <MetadataRow label="Device" value={gpu.model || env.device_type || 'cpu'} />
                        <MetadataRow label="Python" value={env.python_version || 'detected'} mono />
                      </div>
                      {env.validation_status === 'valid_with_warnings' && Array.isArray(env.validation_report?.warnings) && env.validation_report.warnings.length > 0 && (
                        <div className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                          <div className="font-medium">Validation warnings (allowed by policy):</div>
                          <ul className="mt-1 list-disc space-y-0.5 pl-4">
                            {env.validation_report.warnings.slice(0, 4).map((w, idx) => (
                              <li key={idx}>{typeof w === 'string' ? w : w.detail || w.code}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {env.validation_status === 'invalid' && Array.isArray(env.validation_report?.errors) && env.validation_report.errors.length > 0 && (
                        <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] text-rose-200">
                          <div className="font-medium">Blocking validation errors:</div>
                          <ul className="mt-1 list-disc space-y-0.5 pl-4">
                            {env.validation_report.errors.slice(0, 4).map((err, idx) => (
                              <li key={idx}>{typeof err === 'string' ? err : err.detail || err.code}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      <div className="flex items-center justify-between gap-2 border-t pt-2" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                        {!readOnly && (
                          <button
                            type="button"
                            disabled={Boolean(busyAction)}
                            onClick={() =>
                              runAction(`validate env ${env.id}`, () => validateEnvironment(env.id)).then((res) => {
                                if (res) setNotice?.(`Environment "${env.environment_name}" validation: ${res.validation_status || 'checked'}.`)
                              })
                            }
                            className="ws-btn-ghost !min-h-6 px-2 text-[11px]"
                          >
                            <ShieldCheck size={12} /> Validate
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setPlanEnvId(env.id)
                            // Save the choice now, so step 6 can test-run the code before any dataset is added.
                            if (readOnly || workspace?.selected_environment_id === env.id) return
                            runAction('select environment', () =>
                              saveWorkspaceExperimentPlan(workspace.id, { environment_id: env.id, mark_completed: false }),
                            ).then((res) => {
                              if (res) setNotice?.(`“${env.environment_name}” will run your code. You can now test-run it in step 6.`)
                            })
                          }}
                          className={`${isSel ? 'ws-btn-primary' : 'ws-btn-secondary'} !min-h-6 px-3 text-[11px]`}
                        >
                          {isSel ? 'Selected Environment' : 'Select Environment'}
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </DevelopmentCard>

          {/* Panel 4: Experiment Configuration Readiness Checklist & Lock Plan */}
          <DevelopmentCard
            title="4. Checklist"
            subtitle="Everything here must be ticked before you finish this step."
            actions={
              !readOnly && (
                <button
                  type="button"
                  disabled={!planReadyToLock || Boolean(busyAction)}
                  onClick={() =>
                    runAction('save plan', () =>
                      saveWorkspaceExperimentPlan(workspace.id, {
                        dataset_version_id: selectedVersion.id,
                        dataset_split_id: selectedSplit.id,
                        environment_id: selectedEnv.id,
                        mark_completed: true,
                      }),
                    ).then((res) => {
                      if (res) setNotice?.('Locked experiment plan! Stage 6 Code & Implementation is ready.')
                    })
                  }
                  className="ws-btn-success px-4 py-2 text-xs"
                >
                  {busyAction === 'save plan' ? <LoaderCircle size={13} className="animate-spin" /> : <Check size={13} />}
                  Lock Experiment Plan
                </button>
              )
            }
          >
            <div className="grid gap-2 text-xs @xl:grid-cols-2 @4xl:grid-cols-4">
              <div className="ws-card-inset p-2.5">
                <div className="text-[10px] ws-muted">Approved Hypothesis &amp; Solution</div>
                <div className="mt-1 flex items-center gap-1.5 font-medium ws-title">
                  <CheckCircle2 size={13} className="text-emerald-400" />
                  <span className="truncate">{approvedSolutions[0]?.title || approvedHypotheses[0]?.title || 'Approved'}</span>
                </div>
              </div>
              <div className="ws-card-inset p-2.5">
                <div className="text-[10px] ws-muted">Methodology &amp; Architecture</div>
                <div className="mt-1 flex items-center gap-1.5 font-medium ws-title">
                  <CheckCircle2 size={13} className="text-emerald-400" />
                  <span className="truncate">{approvedModels[0]?.model_name || activeMethodology?.title || 'Approved'}</span>
                </div>
              </div>
              <div className="ws-card-inset p-2.5">
                <div className="text-[10px] ws-muted">Dataset Version &amp; Approved Split</div>
                <div className="mt-1">
                  {selectedVersion && splitApproved && selectedSplit?.leakage_check_passed ? (
                    <StatusBadge status="passed" label={`${selectedDataset?.name} · ${selectedSplit.name}`} />
                  ) : (
                    <StatusBadge status="pending" label="Required: approved, leakage-clear split" />
                  )}
                </div>
              </div>
              <div className="ws-card-inset p-2.5">
                <div className="text-[10px] ws-muted">Computer</div>
                <div className="mt-1">
                  {envValid ? (
                    <StatusBadge
                      status={envStatus === 'valid_with_warnings' ? 'warning' : 'passed'}
                      label={
                        envStatus === 'valid_with_warnings'
                          ? `${selectedEnv.environment_name} (warnings)`
                          : selectedEnv.environment_name
                      }
                    />
                  ) : (
                    <StatusBadge
                      status={envStatus === 'invalid' ? 'failed' : 'pending'}
                      label={envStatus === 'invalid' ? 'Invalid environment' : 'Choose & validate a computer'}
                    />
                  )}
                </div>
              </div>
            </div>
          </DevelopmentCard>
        </>
      )}

      {/* Upload Dataset Modal */}
      {uploadOpen && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <form onSubmit={handleUploadDataset} className="ws-modal w-full max-w-lg p-5 space-y-3">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                  <HardDrive size={14} /> Upload Immutable Project Dataset
                </h3>
                <button type="button" onClick={() => setUploadOpen(false)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
              </div>
              <label className="block space-y-1">
                <span className="ws-label">Dataset File (CSV, TSV, JSON/JSONL, TXT, Parquet, WAV, Image, ZIP) *</span>
                <input
                  type="file"
                  required
                  onChange={(e) => setDsFile(e.target.files?.[0] || null)}
                  className="ws-input !py-1.5 text-xs"
                />
              </label>
              <div className="grid gap-3 @xl:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">Dataset Name</span>
                  <input value={dsName} onChange={(e) => setDsName(e.target.value)} className="ws-input text-xs" placeholder="UA-Speech Subset" />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Domain</span>
                  <select value={dsDomain} onChange={(e) => setDsDomain(e.target.value)} className="ws-select text-xs">
                    <option value="speech">speech</option>
                    <option value="nlp">nlp</option>
                    <option value="tabular">tabular</option>
                    <option value="vision">vision</option>
                    <option value="general">general</option>
                  </select>
                </label>
              </div>
              <label className="block space-y-1">
                <span className="ws-label">Target Column (Optional)</span>
                <input value={dsTargetCol} onChange={(e) => setDsTargetCol(e.target.value)} className="ws-input text-xs" placeholder="e.g., severity_label" />
              </label>
              <label className="block space-y-1">
                <span className="ws-label">Description</span>
                <textarea rows={2} value={dsDesc} onChange={(e) => setDsDesc(e.target.value)} className="ws-textarea text-xs" />
              </label>
              <div className="flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <button type="button" onClick={() => setUploadOpen(false)} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
                <button type="submit" disabled={!dsFile || Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs">
                  {busyAction === 'upload dataset' ? <LoaderCircle size={13} className="animate-spin" /> : <Upload size={13} />}
                  Upload &amp; Inspect
                </button>
              </div>
            </form>
          </div>
        </DialogLayer>
      )}

      {/* Environment Detect / Create Modal */}
      {envModalOpen && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <form onSubmit={handleDetectOrCreateEnv} className="ws-modal max-h-[85vh] w-full max-w-lg overflow-y-auto p-5 ws-scrollbar space-y-3">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                  <Server size={14} /> {envMode === 'detect' ? 'Inspect Host Environment' : 'Register Research Environment'}
                </h3>
                <button type="button" onClick={() => setEnvModalOpen(false)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
              </div>
              {envMode === 'create' && (
                <label className="block space-y-1">
                  <span className="ws-label">Environment Name *</span>
                  <input required value={envName} onChange={(e) => setEnvName(e.target.value)} className="ws-input text-xs" />
                </label>
              )}
              <div className="grid gap-3 @xl:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">Target Framework</span>
                  <select value={envFramework} onChange={(e) => setEnvFramework(e.target.value)} className="ws-select text-xs">
                    <option value="pytorch">pytorch</option>
                    <option value="tensorflow">tensorflow</option>
                    <option value="jax">jax</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Target Device</span>
                  <select value={envDevice} onChange={(e) => setEnvDevice(e.target.value)} className="ws-select text-xs">
                    <option value="cpu">CPU</option>
                    <option value="cuda">CUDA GPU</option>
                    <option value="auto">Auto</option>
                  </select>
                </label>
              </div>
              {detectedSnapshot && envMode === 'detect' && (
                <SectionPanel title="What we found on this computer" defaultOpen={false}>
                  <pre className="ws-scrollbar max-h-56 overflow-auto font-mono text-[11px] ws-muted">
                    {JSON.stringify(detectedSnapshot, null, 2)}
                  </pre>
                </SectionPanel>
              )}
              <div className="flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <button type="button" onClick={() => setEnvModalOpen(false)} className="ws-btn-secondary px-3 py-1.5 text-xs">Close</button>
                <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs">
                  {envMode === 'detect' ? 'Run Host Detection' : 'Save & Detect Environment'}
                </button>
              </div>
            </form>
          </div>
        </DialogLayer>
      )}
    </div>
  )
}
