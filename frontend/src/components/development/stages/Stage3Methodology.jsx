import { useMemo, useState } from 'react'
import {
  Check,
  CheckCircle2,
  GitCompare,
  LoaderCircle,
  MessageSquareText,
  Plus,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import {
  ApprovalPanel,
  DevelopmentCard,
  EmptyState,
  MetricCard,
  SectionPanel,
  StageHeader,
  StatusBadge,
  VersionHistory,
} from '../ui/DevPrimitives'
import ResearchCopilotPanel from '../copilot/ResearchCopilotPanel'
import {
  checkMethodologyDatasetCompatibility,
  createWorkspaceMethodology,
  updateWorkspaceMethodology,
} from '../../../services/gapDevelopmentService'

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

function toLineText(val) {
  if (Array.isArray(val)) {
    return val
      .map((item) => (typeof item === 'string' ? item : item?.name || item?.description || JSON.stringify(item)))
      .join('\n')
  }
  return typeof val === 'string' ? val : ''
}

function DynamicListInput({ label, itemsText, onChangeText, placeholder, disabled = false }) {
  const rows = String(itemsText || '').split('\n')
  const [newItem, setNewItem] = useState('')

  const handleAdd = () => {
    if (!newItem.trim()) return
    const next = [...rows.filter((r) => r.trim()), newItem.trim()].join('\n')
    onChangeText(next)
    setNewItem('')
  }

  return (
    <div className="space-y-1.5">
      <label className="ws-label">{label}</label>
      <div className="space-y-1.5">
        {rows.map((row, idx) =>
          row.trim() ? (
            <div key={idx} className="flex items-center gap-1.5">
              <input
                disabled={disabled}
                value={row}
                onChange={(e) => {
                  const copy = [...rows]
                  copy[idx] = e.target.value
                  onChangeText(copy.join('\n'))
                }}
                className="ws-input !min-h-8 text-xs"
              />
              {!disabled && (
                <button
                  type="button"
                  title="Remove item"
                  aria-label="Remove item"
                  onClick={() => {
                    const filtered = rows.filter((_, i) => i !== idx)
                    onChangeText(filtered.join('\n'))
                  }}
                  className="ws-btn-ghost !min-h-8 !px-2 text-red-400"
                >
                  <Trash2 size={12} />
                </button>
              )}
            </div>
          ) : null,
        )}
      </div>
      {!disabled && (
        <div className="flex gap-1.5">
          <input
            value={newItem}
            onChange={(e) => setNewItem(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                handleAdd()
              }
            }}
            placeholder={placeholder}
            className="ws-input !min-h-8 text-xs"
          />
          <button type="button" onClick={handleAdd} className="ws-btn-secondary !min-h-8 px-2.5 text-xs">
            <Plus size={12} /> Add
          </button>
        </div>
      )}
    </div>
  )
}

function deriveInitialForm({ activeMethodology, selectedSolution, linkedHypothesis, snapMeta }) {
  if (activeMethodology) {
    const repro = activeMethodology.reproducibility_requirements
    const reproList = Array.isArray(repro) ? repro : []
    const compRes = activeMethodology.expected_computational_resources
    const compText =
      typeof compRes === 'string'
        ? compRes
        : compRes?.summary || compRes?.notes || (Object.keys(compRes || {}).length ? JSON.stringify(compRes) : '')
    return {
      title: activeMethodology.title || '',
      proposedMethod: activeMethodology.proposed_method || '',
      archDesc: activeMethodology.architecture_description || '',
      componentsText: toLineText(activeMethodology.component_descriptions),
      preprocText: toLineText(activeMethodology.data_preprocessing),
      splitStrategy: activeMethodology.dataset_split_strategy || '',
      baselinesText: toLineText(activeMethodology.baseline_methods),
      trainingStrategy: activeMethodology.training_strategy || '',
      hyperparamsRaw: JSON.stringify(activeMethodology.hyperparameters || {}, null, 2),
      metricsText: toLineText(activeMethodology.evaluation_metrics),
      ablationsText: toLineText(activeMethodology.ablation_studies),
      reproText: Array.isArray(repro) ? reproList.join('\n') : toLineText(repro?.checklist || []),
      statsPlan:
        (!Array.isArray(repro) && repro?.statistical_analysis) ||
        'Paired significance test (Wilcoxon / t-test) across speakers/folds with 95% confidence intervals',
      robustnessPlan:
        (!Array.isArray(repro) && repro?.robustness_evaluation) ||
        'Evaluate SNR degradation, cross-corpus shift, and speaker severity stratification',
      datasetReqs:
        (!Array.isArray(repro) && repro?.dataset_requirements) ||
        (selectedSolution?.dataset_requirements || []).join('; '),
      dataCollection:
        (!Array.isArray(repro) && repro?.data_collection) ||
        'Load immutable verified dataset versions and approved leakage-free splits',
      objectives:
        (!Array.isArray(repro) && repro?.research_objectives) ||
        snapMeta?.researchQuestion ||
        linkedHypothesis?.hypothesis_statement ||
        '',
      computeReqs: compText || '1x workstation CPU / single GPU',
      changeSummary: 'Updated experimental methodology',
    }
  }
  return {
    title: selectedSolution ? `${selectedSolution.title} Protocol` : '',
    proposedMethod: selectedSolution?.proposed_approach || '',
    archDesc: selectedSolution?.technical_reasoning || '',
    componentsText: 'Custom Feature Extractor\nCore Encoder Block\nTask Prediction Head',
    preprocText: 'Validate input format & sampling rate\nNormalize feature representations cleanly per split',
    splitStrategy: 'Speaker-disjoint 70% train / 15% validation / 15% test',
    baselinesText: 'Standard baseline architecture under identical split',
    trainingStrategy: 'AdamW with cosine annealing and early stopping on validation loss',
    hyperparamsRaw: '{\n  "learning_rate": 0.001,\n  "batch_size": 32,\n  "epochs": 25\n}',
    metricsText: (selectedSolution?.evaluation_metrics || ['accuracy', 'f1_score']).join('\n'),
    ablationsText: 'Remove custom component to verify causal contribution',
    reproText: 'Fix random seed across Python/framework\nPin dataset version and split manifest',
    statsPlan: 'Paired bootstrap / Wilcoxon test on held-out validation & test sets (p < 0.05)',
    robustnessPlan: 'Evaluate out-of-distribution speakers, noise perturbation, and slice stability',
    datasetReqs: (selectedSolution?.dataset_requirements || ['Validated domain dataset']).join('; '),
    dataCollection: 'Register immutable project dataset & verify signature/schema',
    objectives: linkedHypothesis?.hypothesis_statement || snapMeta?.description || '',
    computeReqs: 'Single workstation CPU or 1x GPU',
    changeSummary: 'Updated experimental methodology',
  }
}

export default function Stage3Methodology({
  workspace,
  snapMeta,
  approvedHypotheses = [],
  approvedSolutions = [],
  methodologies = [],
  datasets = [],
  readOnly = false,
  busyAction = '',
  runAction,
  onWorkspaceUpdated,
  refreshWorkspace,
  setNotice,
}) {
  const [copilotOpen, setCopilotOpen] = useState(false)
  const [selectedSolutionId, setSelectedSolutionId] = useState(
    () => workspace?.selected_solution_id || approvedSolutions[0]?.id || '',
  )

  const activeMethodology = useMemo(() => {
    if (selectedSolutionId) {
      const bySol = methodologies.find((m) => m.solution_design_id === selectedSolutionId)
      if (bySol) return bySol
    }
    if (workspace?.selected_methodology_id) {
      return methodologies.find((m) => m.id === workspace.selected_methodology_id) || methodologies[0] || null
    }
    return methodologies[0] || null
  }, [methodologies, selectedSolutionId, workspace])

  const selectedSolution = useMemo(
    () => approvedSolutions.find((s) => s.id === (selectedSolutionId || activeMethodology?.solution_design_id)) || approvedSolutions[0] || null,
    [approvedSolutions, selectedSolutionId, activeMethodology],
  )
  const linkedHypothesis = useMemo(
    () => approvedHypotheses.find((h) => h.id === selectedSolution?.hypothesis_id) || approvedHypotheses[0] || null,
    [approvedHypotheses, selectedSolution],
  )

  const formKey = `${activeMethodology?.id || 'draft'}:${activeMethodology?.version || 0}:${selectedSolution?.id || ''}`
  const baseForm = useMemo(
    () => deriveInitialForm({ activeMethodology, selectedSolution, linkedHypothesis, snapMeta }),
    [activeMethodology, selectedSolution, linkedHypothesis, snapMeta],
  )
  const [draftOverrides, setDraftOverrides] = useState({ key: '', fields: {} })
  const form = draftOverrides.key === formKey ? { ...baseForm, ...draftOverrides.fields } : baseForm
  const patchForm = (field, val) =>
    setDraftOverrides((prev) => ({
      key: formKey,
      fields: { ...(prev.key === formKey ? prev.fields : {}), [field]: val },
    }))

  const {
    title,
    objectives,
    proposedMethod,
    archDesc,
    componentsText,
    datasetReqs,
    dataCollection,
    preprocText,
    splitStrategy,
    baselinesText,
    trainingStrategy,
    hyperparamsRaw,
    metricsText,
    ablationsText,
    statsPlan,
    robustnessPlan,
    reproText,
    computeReqs,
    changeSummary,
  } = form

  const setTitle = (v) => patchForm('title', v)
  const setObjectives = (v) => patchForm('objectives', v)
  const setProposedMethod = (v) => patchForm('proposedMethod', v)
  const setArchDesc = (v) => patchForm('archDesc', v)
  const setComponentsText = (v) => patchForm('componentsText', v)
  const setDatasetReqs = (v) => patchForm('datasetReqs', v)
  const setDataCollection = (v) => patchForm('dataCollection', v)
  const setPreprocText = (v) => patchForm('preprocText', v)
  const setSplitStrategy = (v) => patchForm('splitStrategy', v)
  const setBaselinesText = (v) => patchForm('baselinesText', v)
  const setTrainingStrategy = (v) => patchForm('trainingStrategy', v)
  const setHyperparamsRaw = (v) => patchForm('hyperparamsRaw', v)
  const setMetricsText = (v) => patchForm('metricsText', v)
  const setAblationsText = (v) => patchForm('ablationsText', v)
  const setStatsPlan = (v) => patchForm('statsPlan', v)
  const setRobustnessPlan = (v) => patchForm('robustnessPlan', v)
  const setReproText = (v) => patchForm('reproText', v)
  const setComputeReqs = (v) => patchForm('computeReqs', v)
  const setChangeSummary = (v) => patchForm('changeSummary', v)

  const [fieldErrors, setFieldErrors] = useState({})
  const [validationResult, setValidationResult] = useState(null)
  const [compareVersion, setCompareVersion] = useState(null)

  const methCompleted = workspace?.stage_statuses?.methodology === 'completed'

  const validateFields = () => {
    const errs = {}
    if (!title.trim()) errs.title = 'Methodology title is required.'
    if (!proposedMethod.trim()) errs.proposedMethod = 'Proposed method summary is required.'
    if (!archDesc.trim()) errs.archDesc = 'Architecture description is required.'
    if (splitLines(componentsText).length === 0) errs.components = 'Add at least one component.'
    if (splitLines(preprocText).length === 0) errs.preproc = 'Add at least one preprocessing step.'
    if (!splitStrategy.trim()) errs.splitStrategy = 'Split strategy is required.'
    if (splitLines(baselinesText).length === 0) errs.baselines = 'Add at least one baseline method.'
    if (!trainingStrategy.trim()) errs.trainingStrategy = 'Training strategy is required.'
    if (splitLines(metricsText).length === 0) errs.metrics = 'Add at least one evaluation metric.'
    if (parseJsonSafe(hyperparamsRaw, null) === null) errs.hyperparams = 'Hyperparameters must be valid JSON.'
    setFieldErrors(errs)
    return Object.keys(errs).length === 0
  }

  const buildPayload = (approveFlag) => ({
    solution_design_id: selectedSolution?.id || workspace.selected_solution_id,
    title: title.trim(),
    architecture_description: archDesc.trim(),
    component_descriptions: splitLines(componentsText),
    data_preprocessing: splitLines(preprocText),
    dataset_split_strategy: splitStrategy.trim(),
    baseline_methods: splitLines(baselinesText),
    proposed_method: proposedMethod.trim(),
    training_strategy: trainingStrategy.trim(),
    hyperparameters: parseJsonSafe(hyperparamsRaw, {}),
    evaluation_metrics: splitLines(metricsText),
    ablation_studies: splitLines(ablationsText),
    reproducibility_requirements: {
      checklist: splitLines(reproText),
      research_objectives: objectives.trim(),
      dataset_requirements: datasetReqs.trim(),
      data_collection: dataCollection.trim(),
      statistical_analysis: statsPlan.trim(),
      robustness_evaluation: robustnessPlan.trim(),
    },
    expected_computational_resources: { summary: computeReqs.trim() },
    change_summary: changeSummary.trim() || 'Methodology update',
    approve: approveFlag,
  })

  const handleSave = (approveFlag) => {
    if (!validateFields()) {
      setValidationResult({
        valid: false,
        summary: 'Please resolve the highlighted required methodology fields before saving.',
      })
      return
    }
    const payload = buildPayload(approveFlag)
    if (activeMethodology) {
      runAction(approveFlag ? 'approve methodology' : 'save methodology draft', () =>
        updateWorkspaceMethodology(workspace.id, activeMethodology.id, payload),
      ).then((res) => {
        if (res) {
          setValidationResult(null)
          setNotice?.(
            approveFlag
              ? `Approved methodology v${res.methodology?.version || ''}. Stage 4 Model Architecture Design is unlocked.`
              : `Saved methodology draft v${res.methodology?.version || ''}.`,
          )
        }
      })
    } else {
      runAction(approveFlag ? 'create & approve methodology' : 'create methodology draft', () =>
        createWorkspaceMethodology(workspace.id, { mode: 'manual', ...payload }),
      ).then((res) => {
        if (res) {
          setValidationResult(null)
          setNotice?.(
            approveFlag
              ? 'Created and approved methodology. Stage 4 Model Architecture is unlocked.'
              : 'Saved methodology draft.',
          )
        }
      })
    }
  }

  const handleValidateMethodology = async () => {
    const fieldsOk = validateFields()
    if (!fieldsOk) {
      setValidationResult({
        valid: false,
        summary: 'Static field validation failed. Review missing fields below.',
      })
      return
    }
    const firstVersionId = datasets?.[0]?.versions?.[0]?.id
    if (activeMethodology && firstVersionId) {
      const res = await runAction('validate methodology', () =>
        checkMethodologyDatasetCompatibility(activeMethodology.id, firstVersionId, {
          link_if_compatible: false,
          researcher_approved: false,
        }),
      )
      if (res) {
        setValidationResult({
          valid: res.compatible !== false,
          summary: res.compatible !== false
            ? `Methodology fields valid and checked against dataset version (${datasets[0].name}).`
            : `Compatibility issues found: ${(res.issues || res.warnings || []).join('; ')}`,
          details: res,
        })
      }
      return
    }
    setValidationResult({
      valid: true,
      summary: 'All required methodology fields and JSON hyperparameters passed client validation (dataset compatibility check will run once a dataset is uploaded in Stage 5).',
    })
  }

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={3}
        title="Methodology Design"
        description="Build an experiment-ready, versioned scientific protocol covering objectives, dataset rules, splits, baselines, training strategy, statistical plan, and ablations."
        status={methCompleted ? 'approved' : activeMethodology ? 'in_progress' : 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Version" value={activeMethodology ? `v${activeMethodology.version}` : 'Draft'} />
            <MetricCard label="Metrics" value={splitLines(metricsText).length} />
            <MetricCard label="Ablations" value={splitLines(ablationsText).length} />
          </div>
        }
        actions={
          !readOnly && selectedSolution && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() =>
                  runAction('generate methodology', () =>
                    createWorkspaceMethodology(workspace.id, {
                      mode: 'generate',
                      solution_design_id: selectedSolution.id,
                    }),
                  ).then((res) => {
                    if (res) setNotice?.(`Generated methodology "${res.methodology?.title}". Review fields before approving.`)
                  })
                }
                className="ws-btn-primary px-3.5 py-2 text-xs"
              >
                {busyAction === 'generate methodology' ? <LoaderCircle size={13} className="animate-spin" /> : <Sparkles size={13} />}
                Generate with AI
              </button>
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={handleValidateMethodology}
                className="ws-btn-secondary px-3 py-2 text-xs"
              >
                <ShieldCheck size={13} /> Validate Methodology
              </button>
              {activeMethodology && (
                <button
                  type="button"
                  onClick={() => setCopilotOpen((v) => !v)}
                  className={`px-3 py-2 text-xs inline-flex items-center gap-1.5 rounded-md border transition ${
                    copilotOpen ? 'font-medium' : 'ws-btn-secondary'
                  }`}
                  style={
                    copilotOpen
                      ? { borderColor: 'var(--ws-accent-border)', background: 'var(--ws-accent-soft)', color: 'var(--ws-accent)' }
                      : undefined
                  }
                >
                  <MessageSquareText size={13} /> {copilotOpen ? 'Co-pilot Open' : 'Discuss Methodology with AI'}
                </button>
              )}
            </div>
          )
        }
      />

      {!approvedSolutions.length ? (
        <EmptyState
          icon={Sparkles}
          title="Stage 3 requires an approved Solution Design"
          description="Approve at least one solution design in Stage 2 before drafting the experimental methodology."
        />
      ) : (
        <div className={copilotOpen && activeMethodology ? 'grid items-start gap-5 xl:grid-cols-[minmax(0,1.25fr)_minmax(390px,1fr)]' : ''}>
        <div className="space-y-5">
          <DevelopmentCard
            title="Solution Binding & Version Controls"
            subtitle="Methodology versions inherit approved gap snapshot provenance and track every edit."
            actions={
              !readOnly && (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={Boolean(busyAction)}
                    onClick={() => handleSave(false)}
                    className="ws-btn-secondary px-3 py-1.5 text-xs"
                  >
                    <Save size={12} /> Save Draft
                  </button>
                  <button
                    type="button"
                    disabled={Boolean(busyAction)}
                    onClick={() => handleSave(true)}
                    className="ws-btn-success px-3.5 py-1.5 text-xs"
                  >
                    <Check size={12} /> Approve Methodology
                  </button>
                </div>
              )
            }
          >
            <div className="grid gap-3 md:grid-cols-2">
              <label className="space-y-1">
                <span className="ws-label">Approved Solution Design</span>
                <select
                  value={selectedSolution?.id || ''}
                  onChange={(e) => setSelectedSolutionId(e.target.value)}
                  className="ws-select text-xs"
                >
                  {approvedSolutions.map((sol) => (
                    <option key={sol.id} value={sol.id}>
                      {sol.title} ({sol.model_strategy})
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1">
                <span className="ws-label">Methodology Title *</span>
                <input
                  disabled={readOnly}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="ws-input text-xs"
                  placeholder="Protocol title"
                />
                {fieldErrors.title && <p className="text-[11px] text-red-400">{fieldErrors.title}</p>}
              </label>
            </div>
          </DevelopmentCard>

          {validationResult && (
            <div
              className={`${validationResult.valid ? 'ws-alert-success' : 'ws-alert-error'} flex items-center justify-between gap-3 rounded-lg px-4 py-2.5 text-xs`}
            >
              <span className="flex items-center gap-2">
                <CheckCircle2 size={14} />
                {validationResult.summary}
              </span>
              <button type="button" onClick={() => setValidationResult(null)} className="text-xs underline">
                Dismiss
              </button>
            </div>
          )}

          {/* 15 Structured Sections organized in collapsible SectionPanels */}
          <div className="space-y-3">
            <SectionPanel title="1–2. Research Objectives & Hypothesis Linkage" defaultOpen>
              <div className="grid gap-3 md:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">Research Objectives</span>
                  <textarea
                    disabled={readOnly}
                    rows={3}
                    value={objectives}
                    onChange={(e) => setObjectives(e.target.value)}
                    className="ws-textarea text-xs"
                  />
                </label>
                <div className="ws-card p-3 text-xs">
                  <div className="text-[11px] font-medium ws-muted">Bound Approved Hypothesis</div>
                  <p className="mt-1 font-medium ws-title">{linkedHypothesis?.title || '—'}</p>
                  <p className="mt-1 leading-relaxed ws-muted">{linkedHypothesis?.hypothesis_statement || '—'}</p>
                </div>
              </div>
            </SectionPanel>

            <SectionPanel title="3–6. Dataset Requirements, Collection, Preprocessing & Splits" defaultOpen>
              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">3. Dataset Requirements</span>
                  <textarea
                    disabled={readOnly}
                    rows={2}
                    value={datasetReqs}
                    onChange={(e) => setDatasetReqs(e.target.value)}
                    className="ws-textarea text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">4. Data Collection &amp; Provenance Protocol</span>
                  <textarea
                    disabled={readOnly}
                    rows={2}
                    value={dataCollection}
                    onChange={(e) => setDataCollection(e.target.value)}
                    className="ws-textarea text-xs"
                  />
                </label>
                <div>
                  <DynamicListInput
                    disabled={readOnly}
                    label="5. Data Preprocessing Steps *"
                    itemsText={preprocText}
                    onChangeText={setPreprocText}
                    placeholder="Add preprocessing step (e.g., 16kHz resampling)"
                  />
                  {fieldErrors.preproc && <p className="mt-1 text-[11px] text-red-400">{fieldErrors.preproc}</p>}
                </div>
                <label className="space-y-1">
                  <span className="ws-label">6. Train / Validation / Test Split Strategy *</span>
                  <textarea
                    disabled={readOnly}
                    rows={3}
                    value={splitStrategy}
                    onChange={(e) => setSplitStrategy(e.target.value)}
                    className="ws-textarea text-xs"
                    placeholder="e.g., Speaker-disjoint 70% train / 15% val / 15% test"
                  />
                  {fieldErrors.splitStrategy && <p className="text-[11px] text-red-400">{fieldErrors.splitStrategy}</p>}
                </label>
              </div>
            </SectionPanel>

            <SectionPanel title="7–9. Proposed Method, Architecture, Baselines, Training & Hyperparameters" defaultOpen>
              <div className="space-y-3">
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="space-y-1">
                    <span className="ws-label">Proposed Method Summary *</span>
                    <textarea
                      disabled={readOnly}
                      rows={3}
                      value={proposedMethod}
                      onChange={(e) => setProposedMethod(e.target.value)}
                      className="ws-textarea text-xs"
                    />
                    {fieldErrors.proposedMethod && <p className="text-[11px] text-red-400">{fieldErrors.proposedMethod}</p>}
                  </label>
                  <label className="space-y-1">
                    <span className="ws-label">Architecture Description *</span>
                    <textarea
                      disabled={readOnly}
                      rows={3}
                      value={archDesc}
                      onChange={(e) => setArchDesc(e.target.value)}
                      className="ws-textarea text-xs"
                    />
                    {fieldErrors.archDesc && <p className="text-[11px] text-red-400">{fieldErrors.archDesc}</p>}
                  </label>
                </div>

                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <DynamicListInput
                      disabled={readOnly}
                      label="Architectural Components *"
                      itemsText={componentsText}
                      onChangeText={setComponentsText}
                      placeholder="Add architectural component"
                    />
                    {fieldErrors.components && <p className="mt-1 text-[11px] text-red-400">{fieldErrors.components}</p>}
                  </div>
                  <div>
                    <DynamicListInput
                      disabled={readOnly}
                      label="7. Baseline Methods *"
                      itemsText={baselinesText}
                      onChangeText={setBaselinesText}
                      placeholder="Add baseline comparison method"
                    />
                    {fieldErrors.baselines && <p className="mt-1 text-[11px] text-red-400">{fieldErrors.baselines}</p>}
                  </div>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <label className="space-y-1">
                    <span className="ws-label">8. Model Training Strategy *</span>
                    <textarea
                      disabled={readOnly}
                      rows={4}
                      value={trainingStrategy}
                      onChange={(e) => setTrainingStrategy(e.target.value)}
                      className="ws-textarea text-xs"
                    />
                    {fieldErrors.trainingStrategy && <p className="text-[11px] text-red-400">{fieldErrors.trainingStrategy}</p>}
                  </label>
                  <label className="space-y-1">
                    <span className="ws-label">9. Hyperparameters (JSON) *</span>
                    <textarea
                      disabled={readOnly}
                      rows={4}
                      value={hyperparamsRaw}
                      onChange={(e) => setHyperparamsRaw(e.target.value)}
                      className="ws-textarea font-mono text-xs"
                    />
                    {fieldErrors.hyperparams && <p className="text-[11px] text-red-400">{fieldErrors.hyperparams}</p>}
                  </label>
                </div>
              </div>
            </SectionPanel>

            <SectionPanel title="10–13. Evaluation Metrics, Ablation Studies, Statistical & Robustness Plans" defaultOpen={false}>
              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <DynamicListInput
                    disabled={readOnly}
                    label="10. Evaluation Metrics *"
                    itemsText={metricsText}
                    onChangeText={setMetricsText}
                    placeholder="Add evaluation metric (e.g., wer)"
                  />
                  {fieldErrors.metrics && <p className="mt-1 text-[11px] text-red-400">{fieldErrors.metrics}</p>}
                </div>
                <DynamicListInput
                  disabled={readOnly}
                  label="11. Ablation Studies"
                  itemsText={ablationsText}
                  onChangeText={setAblationsText}
                  placeholder="Add controlled ablation check"
                />
                <label className="space-y-1">
                  <span className="ws-label">12. Statistical Significance Analysis Plan</span>
                  <textarea
                    disabled={readOnly}
                    rows={2}
                    value={statsPlan}
                    onChange={(e) => setStatsPlan(e.target.value)}
                    className="ws-textarea text-xs"
                  />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">13. Robustness &amp; Generalization Evaluation</span>
                  <textarea
                    disabled={readOnly}
                    rows={2}
                    value={robustnessPlan}
                    onChange={(e) => setRobustnessPlan(e.target.value)}
                    className="ws-textarea text-xs"
                  />
                </label>
              </div>
            </SectionPanel>

            <SectionPanel title="14–15. Reproducibility Requirements, Compute Budget & Version History" defaultOpen={false}>
              <div className="space-y-4">
                <div className="grid gap-4 md:grid-cols-2">
                  <DynamicListInput
                    disabled={readOnly}
                    label="14. Reproducibility Checklist"
                    itemsText={reproText}
                    onChangeText={setReproText}
                    placeholder="Add reproducibility requirement"
                  />
                  <div className="space-y-3">
                    <label className="block space-y-1">
                      <span className="ws-label">15. Expected Computational Resources</span>
                      <textarea
                        disabled={readOnly}
                        rows={2}
                        value={computeReqs}
                        onChange={(e) => setComputeReqs(e.target.value)}
                        className="ws-textarea text-xs"
                      />
                    </label>
                    {!readOnly && (
                      <label className="block space-y-1">
                        <span className="ws-label">Version Change Summary</span>
                        <input
                          value={changeSummary}
                          onChange={(e) => setChangeSummary(e.target.value)}
                          className="ws-input text-xs"
                          placeholder="Describe revision reason"
                        />
                      </label>
                    )}
                  </div>
                </div>

                {activeMethodology && (
                  <div>
                    <p className="ws-label">Version History (Current: v{activeMethodology.version})</p>
                    <VersionHistory
                      versions={activeMethodology.version_history || []}
                      currentVersion={activeMethodology.version}
                      onCompare={(ver) => setCompareVersion(ver)}
                    />
                  </div>
                )}
              </div>
            </SectionPanel>
          </div>

          {!readOnly && activeMethodology && (
            <ApprovalPanel
              status={methCompleted ? 'approved' : 'proposed'}
              approvedLabel={`Methodology v${activeMethodology.version} Approved for Architecture`}
              pendingLabel={`Approve Methodology v${activeMethodology.version} to unlock Stage 4 Model Architecture`}
              busy={Boolean(busyAction)}
              onApprove={() => handleSave(true)}
              approveText="Approve Methodology"
            />
          )}
        </div>
        {copilotOpen && activeMethodology && (
          <div className="xl:sticky xl:top-4">
            <ResearchCopilotPanel
              workspaceId={workspace.id}
              artifactType="methodology"
              candidate={{ ...activeMethodology, status: methCompleted ? 'approved' : 'draft' }}
              readOnly={readOnly}
              onClose={() => setCopilotOpen(false)}
              onWorkspaceUpdated={onWorkspaceUpdated}
              onRefreshWorkspace={refreshWorkspace}
              onNotice={setNotice}
            />
          </div>
        )}
        </div>
      )}

      {compareVersion && activeMethodology && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="ws-modal max-h-[80vh] w-full max-w-2xl overflow-y-auto p-5 ws-scrollbar">
            <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
              <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                <GitCompare size={14} /> Version Comparison: v{compareVersion.version || compareVersion.version_number} vs Current (v{activeMethodology.version})
              </h3>
              <button type="button" onClick={() => setCompareVersion(null)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
            </div>
            <div className="mt-4 grid gap-3 text-xs sm:grid-cols-2">
              <div className="ws-card-inset p-3 space-y-2">
                <StatusBadge status="draft" label={`Archived v${compareVersion.version || compareVersion.version_number}`} />
                <div>
                  <span className="ws-subtle-text">Proposed Method</span>
                  <p className="mt-0.5 ws-muted">{compareVersion.snapshot?.proposed_method || compareVersion.proposed_method || '—'}</p>
                </div>
                <div>
                  <span className="ws-subtle-text">Training Strategy</span>
                  <p className="mt-0.5 ws-muted">{compareVersion.snapshot?.training_strategy || compareVersion.training_strategy || '—'}</p>
                </div>
              </div>
              <div className="ws-card-inset p-3 space-y-2">
                <StatusBadge status="approved" label={`Current v${activeMethodology.version}`} />
                <div>
                  <span className="ws-subtle-text">Proposed Method</span>
                  <p className="mt-0.5 ws-title">{activeMethodology.proposed_method}</p>
                </div>
                <div>
                  <span className="ws-subtle-text">Training Strategy</span>
                  <p className="mt-0.5 ws-title">{activeMethodology.training_strategy}</p>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
