import { useMemo, useState } from 'react'
import {
  Check,
  Columns2,
  Eye,
  GitBranch,
  Layers,
  LoaderCircle,
  Pencil,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react'
import {
  ActionMenu,
  ApprovalPanel,
  ConfirmationDialog,
  DevelopmentCard,
  EmptyState,
  MetricCard,
  SectionPanel,
  StageHeader,
  StatusBadge,
} from '../ui/DevPrimitives'
import {
  compareModelDesigns,
  createWorkspaceArchitecture,
  listArchitectureComponents,
  patchModelDesign,
  reviewWorkspaceArchitecture,
  validateModelDesign,
} from '../../../services/gapDevelopmentService'
import { deriveArchitectureReadiness } from '../../../utils/gapDevelopment'

function ArchitectureGraphView({ spec }) {
  const [viewMode, setViewMode] = useState('graph')
  const components = Array.isArray(spec?.components) ? spec.components : []
  const connections = Array.isArray(spec?.component_connections) ? spec.component_connections : []

  if (components.length === 0) {
    return (
      <p className="text-xs ws-subtle-text">
        No architecture components defined in specification.
      </p>
    )
  }

  // Deterministic horizontal spacing using real component list & explicit edges only
  const nodeWidth = 190
  const nodeHeight = 68
  const gapX = 56
  const padX = 24
  const padY = 24
  const svgWidth = Math.max(520, components.length * (nodeWidth + gapX) + padX * 2 - gapX)
  const svgHeight = 160

  const posMap = {}
  components.forEach((comp, idx) => {
    const cid = comp.component_id || `comp_${idx + 1}`
    posMap[cid] = {
      x: padX + idx * (nodeWidth + gapX),
      y: padY + 26,
      comp,
    }
  })

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs">
          <GitBranch size={13} className="text-purple-400" />
          <span className="font-medium ws-title">Architecture Computation Graph</span>
          <span className="font-mono text-[11px] ws-subtle-text">
            {components.length} nodes · {connections.length} connections
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setViewMode('graph')}
            className={`ws-nav-pill ${viewMode === 'graph' ? 'ws-nav-pill-active' : ''}`}
          >
            Graph
          </button>
          <button
            type="button"
            onClick={() => setViewMode('table')}
            className={`ws-nav-pill ${viewMode === 'table' ? 'ws-nav-pill-active' : ''}`}
          >
            Structured Table
          </button>
        </div>
      </div>

      {viewMode === 'graph' && connections.length > 0 ? (
        <div
          className="ws-scrollbar overflow-x-auto rounded-lg border p-2"
          style={{ backgroundColor: '#111111', borderColor: 'var(--ws-border-subtle)' }}
        >
          <svg
            width={svgWidth}
            height={svgHeight}
            viewBox={`0 0 ${svgWidth} ${svgHeight}`}
            role="img"
            aria-label={`Architecture component graph for ${spec?.model_name || 'model'}`}
          >
            <defs>
              <marker id="arch-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
                <polygon points="0 0, 8 3, 0 6" fill="#9333ea" />
              </marker>
            </defs>
            {connections.map((edge, idx) => {
              const s = posMap[edge.source]
              const t = posMap[edge.target]
              if (!s || !t) return null
              const x1 = s.x + nodeWidth
              const y1 = s.y + nodeHeight / 2
              const x2 = t.x
              const y2 = t.y + nodeHeight / 2
              const forward = x2 >= x1
              const pathD = forward
                ? `M ${x1} ${y1} C ${x1 + 26} ${y1}, ${x2 - 26} ${y2}, ${x2} ${y2}`
                : `M ${s.x + nodeWidth / 2} ${s.y} Q ${(s.x + t.x) / 2 + nodeWidth / 2} ${s.y - 32}, ${t.x + nodeWidth / 2} ${t.y}`
              return (
                <path
                  key={`${edge.source}-${edge.target}-${idx}`}
                  d={pathD}
                  fill="none"
                  stroke="#9333ea"
                  strokeWidth="1.5"
                  strokeOpacity="0.78"
                  markerEnd="url(#arch-arrow)"
                />
              )
            })}
            {components.map((comp, idx) => {
              const cid = comp.component_id || `comp_${idx + 1}`
              const pos = posMap[cid]
              const shapeIn = Array.isArray(comp.input_shape) ? `[${comp.input_shape.join(',')}]` : ''
              const shapeOut = Array.isArray(comp.output_shape) ? `[${comp.output_shape.join(',')}]` : ''
              const shapeText = shapeIn && shapeOut ? `${shapeIn} -> ${shapeOut}` : shapeOut || shapeIn || comp.category || ''
              return (
                <g key={cid} transform={`translate(${pos.x}, ${pos.y})`}>
                  <rect
                    width={nodeWidth}
                    height={nodeHeight}
                    rx="8"
                    fill="#1b1b1b"
                    stroke="#303030"
                    strokeWidth="1"
                  />
                  <text x="10" y="20" fill="#f5f5f5" fontSize="11" fontWeight="600">
                    {cid.slice(0, 22)}
                  </text>
                  <text x="10" y="36" fill="#a3a3a3" fontSize="10" fontFamily="monospace">
                    {String(comp.registry_key || '').slice(0, 25)}
                  </text>
                  <text x="10" y="54" fill="#737373" fontSize="9.5" fontFamily="monospace">
                    {shapeText.slice(0, 28)}
                  </text>
                </g>
              )
            })}
          </svg>
        </div>
      ) : (
        <div className="ws-scrollbar overflow-x-auto rounded-lg border" style={{ borderColor: 'var(--ws-border-subtle)' }}>
          <table className="w-full min-w-[560px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b ws-muted" style={{ borderColor: 'var(--ws-border-subtle)', backgroundColor: '#141414' }}>
                <th className="px-3 py-2 font-medium">Component ID</th>
                <th className="px-3 py-2 font-medium">Registry Key</th>
                <th className="px-3 py-2 font-medium">Category</th>
                <th className="px-3 py-2 font-medium">Input Shape</th>
                <th className="px-3 py-2 font-medium">Output Shape</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--ws-divider)' }}>
              {components.map((comp, idx) => (
                <tr key={comp.component_id || idx}>
                  <td className="px-3 py-2 font-mono text-[11px] ws-title">{comp.component_id || `comp_${idx + 1}`}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-purple-300">{comp.registry_key}</td>
                  <td className="px-3 py-2 ws-muted">{comp.category}</td>
                  <td className="px-3 py-2 font-mono text-[11px] ws-muted">
                    {Array.isArray(comp.input_shape) ? `[${comp.input_shape.join(', ')}]` : '—'}
                  </td>
                  <td className="px-3 py-2 font-mono text-[11px] ws-muted">
                    {Array.isArray(comp.output_shape) ? `[${comp.output_shape.join(', ')}]` : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export default function Stage4Architecture({
  workspace,
  approvedSolutions = [],
  methodologies = [],
  modelDesigns = [],
  codeProjects = [],
  executionJobs = [],
  readOnly = false,
  busyAction = '',
  runAction,
  setNotice,
}) {
  const [framework, setFramework] = useState('pytorch')
  const [strategiesRaw, setStrategiesRaw] = useState('custom_from_scratch,hybrid_architecture')
  const [domainId, setDomainId] = useState('general')
  const [candidateCount, setCandidateCount] = useState(2)
  const [archSolutionId, setArchSolutionId] = useState('')

  const [detailDesign, setDetailDesign] = useState(null)
  const [editDesign, setEditDesign] = useState(null)
  const [editSpecRaw, setEditSpecRaw] = useState('')
  const [editSummary, setEditSummary] = useState('')
  const [editParseErr, setEditParseErr] = useState('')

  const [compareData, setCompareData] = useState(null)
  const [registryOpen, setRegistryOpen] = useState(false)
  const [registryItems, setRegistryItems] = useState([])
  const [rejectTarget, setRejectTarget] = useState(null)

  const selectedStrategies = useMemo(() => strategiesRaw.split(',').filter(Boolean), [strategiesRaw])

  const selectedArchSolution = useMemo(() => {
    if (archSolutionId) {
      return approvedSolutions.find((s) => s.id === archSolutionId) || approvedSolutions[0] || null
    }
    const preferred = approvedSolutions.find((s) => selectedStrategies.includes(s.model_strategy))
    if (workspace?.selected_solution_id) {
      const wsSol = approvedSolutions.find((s) => s.id === workspace.selected_solution_id)
      if (wsSol && selectedStrategies.includes(wsSol.model_strategy)) return wsSol
    }
    return preferred || approvedSolutions.find((s) => s.id === workspace?.selected_solution_id) || approvedSolutions[0] || null
  }, [approvedSolutions, archSolutionId, selectedStrategies, workspace])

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

  const approvedCount = useMemo(
    () => modelDesigns.filter((m) => m.review_status === 'approved').length,
    [modelDesigns],
  )

  const handleOpenRegistry = async () => {
    if (registryOpen) {
      setRegistryOpen(false)
      return
    }
    const res = await runAction('load component registry', () => listArchitectureComponents())
    if (res) {
      setRegistryItems(res.components || res.items || [])
      setRegistryOpen(true)
    }
  }

  const handleCompare = (design) => {
    const others = modelDesigns.filter((m) => m.id !== design.id).map((m) => m.id)
    if (!others.length) return
    runAction('compare architectures', () => compareModelDesigns(design.id, others)).then((res) => {
      if (res) setCompareData(res)
    })
  }

  const openEditModal = (design) => {
    setEditDesign(design)
    setEditSpecRaw(JSON.stringify(design.architecture_spec || {}, null, 2))
    setEditSummary('Refined component parameters')
    setEditParseErr('')
  }

  const handleSaveSpec = (e) => {
    e.preventDefault()
    if (!editDesign) return
    let parsed
    try {
      parsed = JSON.parse(editSpecRaw)
    } catch (err) {
      setEditParseErr(`Invalid JSON: ${err.message}`)
      return
    }
    runAction(`update architecture ${editDesign.id}`, () =>
      patchModelDesign(editDesign.id, parsed, editSummary.trim() || 'Edited specification'),
    ).then((res) => {
      if (res) {
        setEditDesign(null)
        setNotice?.(`Updated architecture "${editDesign.model_name}". Re-check static validation before approving.`)
      }
    })
  }

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={4}
        title="Model Architecture Design"
        description="Generate, inspect, visualize, and validate custom-from-scratch, hybrid, or justified pretrained architectures. Specification validity does not imply runtime executability."
        status={approvedCount > 0 ? 'approved' : modelDesigns.length > 0 ? 'in_progress' : 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Architectures" value={modelDesigns.length} />
            <MetricCard label="Approved" value={approvedCount} accent={approvedCount > 0 ? '#10b981' : undefined} />
          </div>
        }
        actions={
          <button
            type="button"
            disabled={Boolean(busyAction)}
            onClick={handleOpenRegistry}
            className="ws-btn-secondary px-3 py-2 text-xs"
          >
            <Layers size={13} /> {registryOpen ? 'Hide Component Registry' : 'View Component Registry'}
          </button>
        }
      />

      {!approvedSolutions.length || !activeMethodology ? (
        <EmptyState
          icon={Layers}
          title="Stage 4 requires an approved Solution and Methodology"
          description="Complete Stage 2 Solution Design and Stage 3 Methodology Approval to unlock Model Architecture generation."
        />
      ) : (
        <>
          {!readOnly && (
            <DevelopmentCard
              title="Architecture Generator Configuration"
              subtitle={`Paired Methodology: ${activeMethodology.title} (v${activeMethodology.version}) · Evaluated metrics: ${(activeMethodology.evaluation_metrics || []).join(', ') || 'configured'}`}
            >
              <div className="grid gap-3 md:grid-cols-5">
                <label className="space-y-1 md:col-span-2">
                  <span className="ws-label">Approved Solution Design</span>
                  <select
                    value={selectedArchSolution?.id || ''}
                    onChange={(e) => setArchSolutionId(e.target.value)}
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
                  <span className="ws-label">Framework</span>
                  <select value={framework} onChange={(e) => setFramework(e.target.value)} className="ws-select text-xs">
                    <option value="pytorch">PyTorch</option>
                    <option value="tensorflow">TensorFlow</option>
                    <option value="jax">JAX</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Strategy Policy</span>
                  <select value={strategiesRaw} onChange={(e) => setStrategiesRaw(e.target.value)} className="ws-select text-xs">
                    <option value="custom_from_scratch,hybrid_architecture">Custom + Hybrid</option>
                    <option value="custom_from_scratch">Custom From Scratch Only</option>
                    <option value="hybrid_architecture">Hybrid Only</option>
                    <option value="pretrained_adaptation">Pretrained Adaptation</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Domain &amp; Count</span>
                  <div className="flex gap-1.5">
                    <select value={domainId} onChange={(e) => setDomainId(e.target.value)} className="ws-select text-xs">
                      <option value="general">general</option>
                      <option value="speech">speech</option>
                      <option value="nlp">nlp</option>
                      <option value="vision">vision</option>
                      <option value="tabular">tabular</option>
                    </select>
                    <select value={candidateCount} onChange={(e) => setCandidateCount(Number(e.target.value))} className="ws-select w-20 text-xs">
                      <option value={1}>1</option>
                      <option value={2}>2</option>
                      <option value={3}>3</option>
                    </select>
                  </div>
                </label>
              </div>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <span className="text-[11px] ws-muted">
                  All candidates undergo strict registry, framework, tensor shape, and strategy validation before persistence.
                </span>
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={() =>
                    runAction('generate architectures', () =>
                      createWorkspaceArchitecture(workspace.id, {
                        mode: 'generate',
                        solution_id: selectedArchSolution?.id || workspace.selected_solution_id || approvedSolutions[0].id,
                        methodology_id: activeMethodology.id,
                        domain_id: domainId,
                        framework,
                        strategies: selectedStrategies,
                        count: candidateCount,
                      }),
                    ).then((res) => {
                      if (res?.model_designs?.length) {
                        setNotice?.(`Generated ${res.model_designs.length} validated candidate architecture(s). Review readiness and approve one to proceed.`)
                      }
                    })
                  }
                  className="ws-btn-primary px-4 py-2 text-xs"
                >
                  {busyAction === 'generate architectures' ? <LoaderCircle size={13} className="animate-spin" /> : <Layers size={13} />}
                  Generate Candidate Architectures
                </button>
              </div>
            </DevelopmentCard>
          )}

          {registryOpen && (
            <DevelopmentCard
              title={`Supported Component Registry (${registryItems.length})`}
              subtitle="Components verified by the backend registry for architecture generation."
              actions={
                <button type="button" onClick={() => setRegistryOpen(false)} className="ws-btn-ghost !min-h-7 px-2">
                  <X size={13} />
                </button>
              }
            >
              <div className="grid max-h-64 gap-2 overflow-y-auto ws-scrollbar sm:grid-cols-2 lg:grid-cols-3">
                {registryItems.map((comp) => (
                  <div key={comp.key} className="ws-card-inset p-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-semibold text-purple-300">{comp.key}</span>
                      <span className="text-[10px] ws-subtle-text">{comp.category}</span>
                    </div>
                    <p className="mt-1 text-[11px] ws-muted">{comp.display_name}</p>
                    <p className="mt-1 font-mono text-[10px] ws-subtle-text">
                      {(comp.supported_frameworks || []).join(' · ')}
                    </p>
                  </div>
                ))}
              </div>
            </DevelopmentCard>
          )}

          {compareData && (
            <DevelopmentCard
              title="Architecture Comparison Matrix"
              actions={
                <button type="button" onClick={() => setCompareData(null)} className="ws-btn-ghost !min-h-7 px-2"><X size={13} /></button>
              }
            >
              <div className="overflow-x-auto ws-scrollbar">
                <table className="w-full min-w-[560px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b ws-muted" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                      <th className="py-2 pr-3 font-medium">Architecture</th>
                      <th className="py-2 px-3 font-medium">Strategy / Framework</th>
                      <th className="py-2 px-3 font-medium">Est. Parameters</th>
                      <th className="py-2 px-3 font-medium">Est. Train Memory</th>
                      <th className="py-2 pl-3 font-medium">Spec Valid</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--ws-divider)' }}>
                    {(compareData.designs || compareData.compared_designs || modelDesigns).map((item, idx) => (
                      <tr key={item.id || idx}>
                        <td className="py-2 pr-3 font-medium ws-title">{item.model_name}</td>
                        <td className="py-2 px-3 font-mono text-[11px] ws-muted">{item.strategy || item.model_strategy} · {item.framework}</td>
                        <td className="py-2 px-3 font-mono tabular-nums ws-title">
                          {item.estimated_resources?.estimated_parameters?.toLocaleString() || '—'}
                        </td>
                        <td className="py-2 px-3 font-mono tabular-nums ws-title">
                          {item.estimated_resources?.estimated_training_memory_mb != null
                            ? `${item.estimated_resources.estimated_training_memory_mb} MB`
                            : '—'}
                        </td>
                        <td className="py-2 pl-3">
                          <StatusBadge status={item.validation_report?.status || (item.validation_report?.valid ? 'valid' : 'invalid')} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </DevelopmentCard>
          )}

          {modelDesigns.length === 0 ? (
            <EmptyState
              icon={Layers}
              title="No model architecture candidates generated yet"
              description="Configure framework and strategy above and click Generate Candidate Architectures."
            />
          ) : (
            <div className="space-y-4">
              {modelDesigns.map((m) => {
                const spec = m.architecture_spec || {}
                const val = m.validation_report || {}
                const est = m.estimated_resources || val.estimated_resources || {}
                const readiness = deriveArchitectureReadiness(m, codeProjects, executionJobs)
                const strategy = m.strategy || m.model_strategy || spec.model_strategy
                const inShape = Array.isArray(spec.input_specification?.shape)
                  ? `[${spec.input_specification.shape.join(', ')}]`
                  : spec.input_specification?.modality || '—'
                const outShape = Array.isArray(spec.output_specification?.shape)
                  ? `[${spec.output_specification.shape.join(', ')}]`
                  : spec.output_specification?.description || '—'

                return (
                  <DevelopmentCard
                    key={m.id}
                    title={m.model_name || spec.model_name}
                    badge={
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge status={m.review_status} />
                        <StatusBadge status={val.status || (val.valid ? 'valid' : 'invalid')} label={`Spec: ${(val.status || 'checked').replaceAll('_', ' ')}`} />
                      </div>
                    }
                    subtitle={`${m.framework} · ${strategy} · ${spec.architecture_type || 'custom'} · v${m.version_number || 1}`}
                    actions={
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button type="button" onClick={() => setDetailDesign(m)} className="ws-btn-ghost !min-h-7 px-2 text-[11px]">
                          <Eye size={12} /> View Architecture
                        </button>
                        {modelDesigns.length >= 2 && (
                          <button type="button" onClick={() => handleCompare(m)} className="ws-btn-ghost !min-h-7 px-2 text-[11px]">
                            <Columns2 size={12} /> Compare
                          </button>
                        )}
                        {!readOnly && (
                          <ActionMenu
                            items={[
                              {
                                label: 'Re-run Static Validation',
                                disabled: Boolean(busyAction),
                                onClick: () =>
                                  runAction(`validate model ${m.id}`, () => validateModelDesign(m.id)).then((res) => {
                                    if (res) setNotice?.(`Re-validated "${m.model_name}".`)
                                  }),
                              },
                              { label: 'Edit Architecture Spec', onClick: () => openEditModal(m) },
                              ...(m.review_status !== 'rejected'
                                ? [{ label: 'Reject Architecture', tone: 'danger', onClick: () => setRejectTarget(m) }]
                                : []),
                            ]}
                          />
                        )}
                      </div>
                    }
                  >
                    <div className="space-y-4">
                      {spec.description && <p className="text-xs leading-relaxed ws-muted">{spec.description}</p>}

                      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                        <MetricCard
                          label="Est. Parameters"
                          value={est.estimated_parameters != null ? Number(est.estimated_parameters).toLocaleString() : '—'}
                          subvalue="Pre-runtime estimate"
                        />
                        <MetricCard
                          label="Est. Train Memory"
                          value={est.estimated_training_memory_mb != null ? `${est.estimated_training_memory_mb} MB` : '—'}
                          subvalue={`Batch ${est.assumed_batch_size || 32}`}
                        />
                        <MetricCard label="Input Contract" value={inShape} />
                        <MetricCard label="Output Contract" value={outShape} />
                      </div>

                      {/* Real component-connection graph / structured table */}
                      <ArchitectureGraphView spec={spec} />

                      {/* Separated Spec Validation vs Execution Readiness */}
                      <SectionPanel title="Specification vs. Execution Readiness (Separated)" defaultOpen>
                        <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">1. Spec Validation</div>
                            <div className="mt-1"><StatusBadge status={readiness.specificationValidation} /></div>
                          </div>
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">2. Code Generation</div>
                            <div className="mt-1"><StatusBadge status={readiness.codeGeneration} /></div>
                          </div>
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">3. Static Code Check</div>
                            <div className="mt-1"><StatusBadge status={readiness.staticCodeCheck} /></div>
                          </div>
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">4. Runtime Init</div>
                            <div className="mt-1"><StatusBadge status={readiness.runtimeInitialization} /></div>
                          </div>
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">5. Forward / Backward</div>
                            <div className="mt-1"><StatusBadge status={readiness.forwardBackwardPass} /></div>
                          </div>
                          <div className="ws-card p-2.5">
                            <div className="text-[10px] ws-muted">6. Readiness</div>
                            <div className="mt-1"><StatusBadge status={readiness.implementationReadiness} /></div>
                          </div>
                        </div>
                        <p className="mt-2 flex items-center gap-1.5 text-[11px] ws-subtle-text">
                          <ShieldAlert size={12} className="text-amber-400 shrink-0" />
                          {val.validation_disclaimer || 'Specification validity checks schema, registry, and tensor shapes only. Generate code in Stage 6 and run inside the isolated sandbox before trusting runtime behavior.'}
                        </p>
                      </SectionPanel>

                      <div className="grid gap-3 text-xs sm:grid-cols-2">
                        {m.candidate_summary?.technical_rationale && (
                          <div className="ws-card-inset p-3">
                            <div className="text-[11px] font-medium ws-muted">Technical Reasoning</div>
                            <p className="mt-1 leading-relaxed ws-title">{m.candidate_summary.technical_rationale}</p>
                          </div>
                        )}
                        {(spec.limitations || []).length > 0 && (
                          <div className="ws-card-inset p-3">
                            <div className="text-[11px] font-medium text-amber-400">Limitations</div>
                            <ul className="mt-1 list-disc space-y-0.5 pl-4 ws-muted">
                              {spec.limitations.slice(0, 3).map((lim, i) => <li key={i}>{lim}</li>)}
                            </ul>
                          </div>
                        )}
                      </div>

                      {!readOnly && (
                        <ApprovalPanel
                          status={m.review_status}
                          note={m.review_notes}
                          busy={Boolean(busyAction)}
                          onApprove={() =>
                            runAction(`approve architecture ${m.id}`, () =>
                              reviewWorkspaceArchitecture(workspace.id, m.id, { status: 'approved' }),
                            ).then((res) => {
                              if (res) setNotice?.(`Approved architecture "${m.model_name}". Stage 5 Experiment Planning and Stage 6 Code Generation are unlocked.`)
                            })
                          }
                          onReject={m.review_status !== 'rejected' ? () => setRejectTarget(m) : null}
                          approveText="Approve Architecture"
                          rejectText="Reject"
                        />
                      )}
                    </div>
                  </DevelopmentCard>
                )
              })}
            </div>
          )}
        </>
      )}

      {detailDesign && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="ws-modal max-h-[85vh] w-full max-w-3xl overflow-y-auto p-5 ws-scrollbar space-y-4">
            <div className="flex items-start justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-semibold ws-title">{detailDesign.model_name}</h3>
                  <StatusBadge status={detailDesign.review_status} />
                </div>
                <p className="mt-0.5 font-mono text-[11px] ws-subtle-text">
                  ID: {detailDesign.id} · Snapshot: {detailDesign.finalized_snapshot_id || workspace.finalized_snapshot_id}
                </p>
              </div>
              <button type="button" onClick={() => setDetailDesign(null)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
            </div>
            {(detailDesign.validation_report?.passed_checks || []).length > 0 && (
              <div>
                <div className="ws-label">Validation Checks</div>
                <div className="space-y-1.5">
                  {detailDesign.validation_report.passed_checks.map((chk, i) => (
                    <div key={i} className="ws-card-inset flex items-center gap-2 px-3 py-2 text-xs">
                      <ShieldCheck size={13} className="text-emerald-400 shrink-0" />
                      <span className="font-mono text-[11px] ws-title">{chk.check}</span>
                      <span className="ws-muted">— {chk.detail}</span>
                    </div>
                  ))}
                  {(detailDesign.validation_report.warnings || []).map((w, i) => (
                    <div key={i} className="ws-alert-warning px-3 py-2 text-xs">
                      <strong>{w.code}:</strong> {w.detail}
                    </div>
                  ))}
                </div>
              </div>
            )}
            <div>
              <div className="ws-label">Machine-Readable ArchitectureSpecification JSON</div>
              <pre
                className="ws-scrollbar max-h-80 overflow-auto rounded-lg border p-3 font-mono text-[11px] ws-title"
                style={{ backgroundColor: '#111111', borderColor: 'var(--ws-border-subtle)' }}
              >
                {JSON.stringify(detailDesign.architecture_spec || {}, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}

      {editDesign && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <form onSubmit={handleSaveSpec} className="ws-modal max-h-[85vh] w-full max-w-3xl overflow-y-auto p-5 ws-scrollbar space-y-3">
            <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
              <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                <Pencil size={14} /> Edit Architecture Specification ({editDesign.model_name})
              </h3>
              <button type="button" onClick={() => setEditDesign(null)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
            </div>
            <label className="block space-y-1">
              <span className="ws-label">Change Summary</span>
              <input value={editSummary} onChange={(e) => setEditSummary(e.target.value)} className="ws-input text-xs" />
            </label>
            <label className="block space-y-1">
              <span className="ws-label">ArchitectureSpecification JSON</span>
              <textarea
                rows={14}
                value={editSpecRaw}
                onChange={(e) => {
                  setEditSpecRaw(e.target.value)
                  setEditParseErr('')
                }}
                className="ws-textarea font-mono text-[11px]"
              />
            </label>
            {editParseErr && <p className="text-xs text-red-400">{editParseErr}</p>}
            <div className="flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
              <button type="button" onClick={() => setEditDesign(null)} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
              <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs"><Check size={13} /> Save Revision</button>
            </div>
          </form>
        </div>
      )}

      <ConfirmationDialog
        open={Boolean(rejectTarget)}
        title="Reject Architecture Design"
        message={`Reject "${rejectTarget?.model_name}"? Rejected architectures cannot proceed to code generation.`}
        confirmLabel="Reject Architecture"
        tone="danger"
        requireNote
        noteLabel="Rejection reason"
        busy={Boolean(busyAction)}
        onClose={() => setRejectTarget(null)}
        onConfirm={(note) => {
          const target = rejectTarget
          setRejectTarget(null)
          runAction(`reject architecture ${target.id}`, () =>
            reviewWorkspaceArchitecture(workspace.id, target.id, { status: 'rejected', review_notes: note }),
          ).then((res) => {
            if (res) setNotice?.(`Rejected architecture "${target.model_name}".`)
          })
        }}
      />
    </div>
  )
}
