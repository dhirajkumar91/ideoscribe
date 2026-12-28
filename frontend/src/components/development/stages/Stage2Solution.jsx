import { useMemo, useState } from 'react'
import {
  Box,
  Check,
  Columns2,
  Cpu,
  Layers,
  LoaderCircle,
  MessageSquareText,
  Pencil,
  Plus,
  Sparkles,
  X,
} from 'lucide-react'
import {
  ActionMenu,
  ApprovalPanel,
  ConfirmationDialog,
  DevelopmentCard,
  EmptyState,
  MetricCard,
  StageHeader,
  StatusBadge,
  VersionHistory,
  DialogLayer,
} from '../ui/DevPrimitives'
import ResearchCopilotPanel from '../copilot/ResearchCopilotPanel'
import {
  createWorkspaceSolutions,
  updateWorkspaceSolution,
} from '../../../services/gapDevelopmentService'

const STRATEGIES = [
  {
    key: 'custom_from_scratch',
    title: 'Custom From Scratch',
    Icon: Cpu,
    summary: 'Design domain-specific layers, feature extractors, and inductive biases tailored directly to the gap.',
    advantages: 'Zero pretrained weight assumptions; full architectural control.',
    limitations: 'Requires disciplined regularization on small datasets.',
    resources: 'Low–Medium VRAM (custom footprint)',
  },
  {
    key: 'hybrid_architecture',
    title: 'Hybrid Architecture',
    Icon: Layers,
    summary: 'Combine custom signal/domain frontends with established encoder or fusion blocks.',
    advantages: 'Balances domain priors with proven representation backbones.',
    limitations: 'Higher interface & tensor-shape integration complexity.',
    resources: 'Medium VRAM & training budget',
  },
  {
    key: 'pretrained_adaptation',
    title: 'Pretrained Adaptation',
    Icon: Box,
    summary: 'Adapt an existing pretrained foundation backbone only with explicit scientific justification.',
    advantages: 'Strong transfer representations when labeled data is scarce.',
    limitations: 'Must justify why scratch/hybrid approaches cannot close the gap.',
    resources: 'Medium–High VRAM depending on backbone',
  },
]

function splitLines(text) {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

export default function Stage2Solution({
  workspace,
  snapMeta,
  approvedHypotheses = [],
  solutions = [],
  readOnly = false,
  busyAction = '',
  runAction,
  onWorkspaceUpdated,
  refreshWorkspace,
  setNotice,
}) {
  const [selectedHypId, setSelectedHypId] = useState(
    () => workspace?.selected_hypothesis_id || approvedHypotheses[0]?.id || '',
  )
  const [strategy, setStrategy] = useState('custom_from_scratch')
  const [justification, setJustification] = useState('')
  const [formOpen, setFormOpen] = useState(false)

  const [title, setTitle] = useState('')
  const [researchProblem, setResearchProblem] = useState('')
  const [approach, setApproach] = useState('')
  const [reasoning, setReasoning] = useState('')
  const [advantages, setAdvantages] = useState('')
  const [limitations, setLimitations] = useState('')
  const [compute, setCompute] = useState('Single workstation CPU or 1x GPU')

  const defaultResearchProblem = useMemo(
    () => (snapMeta.description || snapMeta.title || '').trim().slice(0, 4000),
    [snapMeta.description, snapMeta.title],
  )
  const effectiveResearchProblem = researchProblem.trim() || defaultResearchProblem

  const [compareOpen, setCompareOpen] = useState(false)
  const [editTarget, setEditTarget] = useState(null)
  const [editDraft, setEditDraft] = useState({})
  const [rejectTarget, setRejectTarget] = useState(null)
  const [copilotSolId, setCopilotSolId] = useState(null)

  const copilotSol = useMemo(
    () => solutions.find((s) => s.id === copilotSolId) || null,
    [solutions, copilotSolId],
  )

  const effectiveHypId = useMemo(() => {
    if (approvedHypotheses.some((h) => h.id === selectedHypId)) return selectedHypId
    if (approvedHypotheses.some((h) => h.id === workspace?.selected_hypothesis_id)) {
      return workspace.selected_hypothesis_id
    }
    return approvedHypotheses[0]?.id || ''
  }, [approvedHypotheses, selectedHypId, workspace])

  const approvedSolCount = useMemo(
    () => solutions.filter((s) => s.status === 'approved').length,
    [solutions],
  )

  const openEdit = (sol) => {
    setEditTarget(sol)
    setEditDraft({
      title: sol.title || '',
      model_strategy: sol.model_strategy || 'custom_from_scratch',
      pretrained_justification: sol.pretrained_justification || '',
      proposed_approach: sol.proposed_approach || '',
      technical_reasoning: sol.technical_reasoning || '',
      expected_advantages: (sol.expected_advantages || []).join('\n'),
      limitations: (sol.limitations || []).join('\n'),
      implementation_complexity: sol.implementation_complexity || 'medium',
    })
  }

  const handleGenerate = () => {
    if (!effectiveHypId) return
    runAction('generate solutions', () =>
      createWorkspaceSolutions(workspace.id, {
        mode: 'generate',
        hypothesis_id: effectiveHypId,
        strategies: [strategy],
        pretrained_justification: strategy === 'pretrained_adaptation' ? justification.trim() : '',
      }),
    ).then((res) => {
      if (res) {
        setNotice?.(`Generated ${(res.solution_designs || []).length} solution candidate(s) preserving "${strategy}".`)
      }
    })
  }

  const handleCreateManual = (e) => {
    e.preventDefault()
    if (!effectiveHypId) return
    if (!effectiveResearchProblem) {
      setNotice?.('Please enter a research problem statement before saving the solution proposal.')
      return
    }
    runAction('create solution', () =>
      createWorkspaceSolutions(workspace.id, {
        mode: 'manual',
        hypothesis_id: effectiveHypId,
        title: title.trim(),
        model_strategy: strategy,
        pretrained_justification: justification.trim(),
        research_problem: effectiveResearchProblem,
        proposed_approach: approach.trim(),
        technical_reasoning: reasoning.trim(),
        expected_advantages: splitLines(advantages),
        limitations: splitLines(limitations).length ? splitLines(limitations) : ['Requires controlled empirical validation'],
        computational_requirements: { summary: compute.trim() },
      }),
    ).then((res) => {
      if (res) {
        setTitle('')
        setResearchProblem('')
        setApproach('')
        setReasoning('')
        setAdvantages('')
        setLimitations('')
        setFormOpen(false)
        setNotice?.('Saved solution design proposal. Approve it to proceed to Stage 3 Methodology.')
      }
    })
  }

  const handleSaveEdit = (e) => {
    e.preventDefault()
    if (!editTarget) return
    runAction(`edit solution ${editTarget.id}`, () =>
      updateWorkspaceSolution(workspace.id, editTarget.id, {
        title: editDraft.title.trim(),
        model_strategy: editDraft.model_strategy,
        pretrained_justification: editDraft.pretrained_justification,
        proposed_approach: editDraft.proposed_approach.trim(),
        technical_reasoning: editDraft.technical_reasoning.trim(),
        expected_advantages: splitLines(editDraft.expected_advantages),
        limitations: splitLines(editDraft.limitations),
        implementation_complexity: editDraft.implementation_complexity,
      }),
    ).then((res) => {
      if (res) {
        setEditTarget(null)
        setNotice?.('Updated solution design.')
      }
    })
  }

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={2}
        title="Approach: how will you tackle it?"
        description="Pick how you will test your hypothesis: a new model built from scratch, a mix of new parts and an existing model, or an adapted pre-trained model."
        status={approvedSolCount > 0 ? 'approved' : solutions.length > 0 ? 'in_progress' : 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Candidates" value={solutions.length} />
            <MetricCard label="Approved" value={approvedSolCount} accent={approvedSolCount > 0 ? '#10b981' : undefined} />
          </div>
        }
        actions={
          solutions.length >= 2 && (
            <button
              type="button"
              onClick={() => setCompareOpen((v) => !v)}
              className="ws-btn-secondary px-3 py-2 text-xs"
            >
              <Columns2 size={13} /> {compareOpen ? 'Hide Comparison' : 'Compare Candidates'}
            </button>
          )
        }
      />

      {!approvedHypotheses.length ? (
        <EmptyState
          icon={Layers}
          title="Approve a hypothesis first"
          description="Go back to step 1 and approve at least one hypothesis."
        />
      ) : (
        <>
          {!readOnly && (
            <DevelopmentCard
              title="Choose an approach type"
              subtitle="Pick an approach type and a hypothesis, then generate candidates or write your own."
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={Boolean(busyAction) || (strategy === 'pretrained_adaptation' && !justification.trim())}
                    onClick={handleGenerate}
                    className="ws-btn-primary px-3.5 py-1.5 text-xs"
                  >
                    {busyAction === 'generate solutions' ? <LoaderCircle size={13} className="animate-spin" /> : <Sparkles size={13} />}
                    Generate candidate solutions
                  </button>
                  <button
                    type="button"
                    disabled={Boolean(busyAction)}
                    onClick={() => setFormOpen((v) => !v)}
                    className="ws-btn-secondary px-3 py-1.5 text-xs"
                  >
                    <Plus size={13} /> Create Manually
                  </button>
                </div>
              }
            >
              <div className="space-y-4">
                <div className="grid gap-3 @2xl:grid-cols-3">
                  {STRATEGIES.map((item) => {
                    const Icon = item.Icon
                    const selected = strategy === item.key
                    return (
                      <button
                        key={item.key}
                        type="button"
                        onClick={() => setStrategy(item.key)}
                        className="flex flex-col justify-between rounded-lg border p-3.5 text-left transition-colors"
                        style={{
                          backgroundColor: selected ? 'var(--ws-accent-soft)' : 'var(--ws-card-inset)',
                          borderColor: selected ? 'var(--ws-accent)' : 'var(--ws-border-subtle)',
                        }}
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2">
                            <span className="flex items-center gap-2 text-xs font-semibold ws-title">
                              <Icon size={14} className={selected ? 'text-purple-400' : 'ws-muted'} />
                              {item.title}
                            </span>
                            {selected && <StatusBadge status="approved" label="Selected" />}
                          </div>
                          <p className="mt-1.5 text-[11px] leading-relaxed ws-muted">{item.summary}</p>
                        </div>
                        <div className="mt-3 space-y-1 border-t pt-2 text-[10px]" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                          <div className="text-emerald-400">+ {item.advantages}</div>
                          <div className="ws-subtle-text">- {item.limitations}</div>
                          <div className="font-mono ws-muted">Compute: {item.resources}</div>
                        </div>
                      </button>
                    )
                  })}
                </div>

                <div className="grid gap-3 @2xl:grid-cols-2">
                  <label className="space-y-1">
                    <span className="ws-label">For hypothesis</span>
                    <select
                      value={effectiveHypId}
                      onChange={(e) => setSelectedHypId(e.target.value)}
                      className="ws-select text-xs"
                    >
                      {approvedHypotheses.map((h) => (
                        <option key={h.id} value={h.id}>
                          {h.title}
                        </option>
                      ))}
                    </select>
                  </label>
                  {strategy === 'pretrained_adaptation' && (
                    <label className="space-y-1">
                      <span className="ws-label">Explicit Pretrained Justification *</span>
                      <input
                        required
                        value={justification}
                        onChange={(e) => setJustification(e.target.value)}
                        className="ws-input text-xs"
                        placeholder="Why custom-from-scratch and hybrid designs cannot solve this gap..."
                      />
                    </label>
                  )}
                </div>

                {formOpen && (
                  <form onSubmit={handleCreateManual} className="ws-card-inset grid gap-3 p-4 @2xl:grid-cols-2">
                    <label className="space-y-1 @2xl:col-span-2">
                      <span className="ws-label">Solution Title *</span>
                      <input required maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} className="ws-input text-xs" placeholder="e.g., Learnable Scattering + Sparse Cross-Attention Network" />
                    </label>
                    {!defaultResearchProblem && (
                      <label className="space-y-1 md:col-span-2">
                        <span className="ws-label">Research Problem *</span>
                        <textarea required maxLength={4000} rows={2} value={researchProblem} onChange={(e) => setResearchProblem(e.target.value)} className="ws-textarea text-xs" placeholder="State the verified research problem this solution addresses..." />
                      </label>
                    )}
                    <label className="space-y-1">
                      <span className="ws-label">Proposed Technical Approach *</span>
                      <textarea required maxLength={6000} rows={3} value={approach} onChange={(e) => setApproach(e.target.value)} className="ws-textarea text-xs" placeholder="Describe architecture components, feature pipeline, and training objective..." />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Technical Reasoning *</span>
                      <textarea required maxLength={6000} rows={3} value={reasoning} onChange={(e) => setReasoning(e.target.value)} className="ws-textarea text-xs" placeholder="Why this directly resolves the gap identified in the snapshot..." />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Expected Advantages (one per line)</span>
                      <textarea rows={2} value={advantages} onChange={(e) => setAdvantages(e.target.value)} className="ws-textarea text-xs" />
                    </label>
                    <label className="space-y-1">
                      <span className="ws-label">Limitations &amp; Risks (one per line) *</span>
                      <textarea required rows={2} value={limitations} onChange={(e) => setLimitations(e.target.value)} className="ws-textarea text-xs" placeholder="Higher hyper-parameter sensitivity" />
                    </label>
                    <label className="space-y-1 @2xl:col-span-2">
                      <span className="ws-label">Resource Requirements</span>
                      <input value={compute} onChange={(e) => setCompute(e.target.value)} className="ws-input text-xs" />
                    </label>
                    <div className="@2xl:col-span-2 flex justify-end gap-2">
                      <button type="button" onClick={() => setFormOpen(false)} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
                      <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs">
                        <Plus size={13} /> Save Solution Proposal
                      </button>
                    </div>
                  </form>
                )}
              </div>
            </DevelopmentCard>
          )}

          {compareOpen && solutions.length >= 2 && (
            <DevelopmentCard
              title="Compare the candidates"
              actions={
                <button type="button" onClick={() => setCompareOpen(false)} className="ws-btn-ghost !min-h-7 px-2">
                  <X size={13} />
                </button>
              }
            >
              <div className="overflow-x-auto ws-scrollbar">
                <table className="w-full min-w-[600px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b ws-muted" style={{ borderColor: 'var(--ws-border-subtle)' }}>
                      <th className="py-2 pr-3 font-medium">Candidate</th>
                      <th className="py-2 px-3 font-medium">Strategy</th>
                      <th className="py-2 px-3 font-medium">Complexity</th>
                      <th className="py-2 px-3 font-medium">Advantages</th>
                      <th className="py-2 px-3 font-medium">Limitations</th>
                      <th className="py-2 pl-3 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y" style={{ borderColor: 'var(--ws-divider)' }}>
                    {solutions.map((s) => (
                      <tr key={s.id}>
                        <td className="py-2.5 pr-3 font-medium ws-title">{s.title}</td>
                        <td className="py-2.5 px-3 font-mono text-[11px] ws-muted">{s.model_strategy}</td>
                        <td className="py-2.5 px-3 capitalize ws-muted">{s.implementation_complexity || 'medium'}</td>
                        <td className="py-2.5 px-3 ws-muted">{(s.expected_advantages || []).slice(0, 2).join('; ') || '—'}</td>
                        <td className="py-2.5 px-3 ws-muted">{(s.limitations || []).slice(0, 2).join('; ') || '—'}</td>
                        <td className="py-2.5 pl-3"><StatusBadge status={s.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </DevelopmentCard>
          )}

          {solutions.length === 0 ? (
            <EmptyState
              icon={Cpu}
              title="No approaches yet"
              description="Choose an approach type above and click “Generate candidate solutions”, or create one yourself."
            />
          ) : (
            <div className={copilotSol ? 'grid items-start gap-5 @5xl:grid-cols-[minmax(0,1.15fr)_minmax(390px,1fr)]' : ''}>
              <div className={`grid gap-4 ${copilotSol ? 'grid-cols-1' : '@4xl:grid-cols-2'}`}>
              {solutions.map((sol) => {
                const isCopilotOpen = copilotSol?.id === sol.id
                return (
                <DevelopmentCard
                  key={sol.id}
                  title={sol.title}
                  badge={
                    <div className="flex items-center gap-1.5">
                      <span className="rounded border px-1.5 py-0.5 font-mono text-[10px] text-cyan-300" style={{ borderColor: 'rgba(6, 182, 212, 0.35)', background: 'rgba(6, 182, 212, 0.08)' }}>
                        v{sol.version || 1}
                      </span>
                      <StatusBadge status={sol.status} />
                    </div>
                  }
                  subtitle={`Strategy: ${sol.model_strategy} · Complexity: ${sol.implementation_complexity || 'medium'}`}
                  actions={
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setCopilotSolId(isCopilotOpen ? null : sol.id)}
                        className={`!min-h-7 px-2.5 text-[11px] inline-flex items-center gap-1 rounded-md border transition ${
                          isCopilotOpen ? 'font-medium' : 'ws-btn-secondary'
                        }`}
                        style={
                          isCopilotOpen
                            ? { borderColor: 'var(--ws-accent-border)', background: 'var(--ws-accent-soft)', color: 'var(--ws-accent)' }
                            : undefined
                        }
                        title="Discuss and refine this approach with the AI"
                      >
                        <MessageSquareText size={12} /> {isCopilotOpen ? 'Co-pilot Open' : 'Discuss with AI'}
                      </button>
                      {!readOnly && (
                        <ActionMenu
                          items={[
                            { label: 'Edit Solution', onClick: () => openEdit(sol) },
                            ...(sol.status !== 'rejected'
                              ? [{ label: 'Reject Proposal', tone: 'danger', onClick: () => setRejectTarget(sol) }]
                              : []),
                          ]}
                        />
                      )}
                    </div>
                  }
                >
                  <div className="space-y-3 text-xs">
                    <div>
                      <div className="text-[11px] font-medium ws-muted">Technical Approach</div>
                      <p className="mt-0.5 leading-relaxed ws-title">{sol.proposed_approach}</p>
                    </div>
                    <div>
                      <div className="text-[11px] font-medium ws-muted">Technical Reasoning</div>
                      <p className="mt-0.5 leading-relaxed ws-muted">{sol.technical_reasoning}</p>
                    </div>
                    {sol.pretrained_justification && (
                      <div className="ws-card-inset p-2.5">
                        <div className="text-[10px] font-medium uppercase tracking-wider text-amber-400">
                          Pretrained Adaptation Justification
                        </div>
                        <p className="mt-0.5 text-xs ws-title">{sol.pretrained_justification}</p>
                      </div>
                    )}
                    <div className="grid gap-2.5 @xl:grid-cols-2">
                      <div>
                        <div className="text-[11px] font-medium text-emerald-400">Expected Advantages</div>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 ws-muted">
                          {(sol.expected_advantages || []).length ? (
                            sol.expected_advantages.slice(0, 3).map((a, i) => <li key={i}>{a}</li>)
                          ) : (
                            <li>Defined in methodology</li>
                          )}
                        </ul>
                      </div>
                      <div>
                        <div className="text-[11px] font-medium text-amber-400">Limitations &amp; Risks</div>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 ws-muted">
                          {(sol.limitations || []).slice(0, 3).map((l, i) => <li key={i}>{l}</li>)}
                        </ul>
                      </div>
                    </div>
                    {(sol.unresolved_questions || []).length > 0 && (
                      <div>
                        <div className="text-[11px] font-medium ws-muted">Open questions</div>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 ws-subtle-text">
                          {sol.unresolved_questions.slice(0, 2).map((q, i) => <li key={i}>{q}</li>)}
                        </ul>
                      </div>
                    )}
                    {(sol.version_history || []).length > 0 && (
                      <div>
                        <div className="text-[11px] font-medium ws-muted">Revision History (Current: v{sol.version || 1})</div>
                        <VersionHistory
                          versions={sol.version_history || []}
                          currentVersion={sol.version || 1}
                        />
                      </div>
                    )}
                    {!readOnly && (
                      <ApprovalPanel
                        status={sol.status}
                        note={sol.review_notes}
                        busy={Boolean(busyAction)}
                        onApprove={() =>
                          runAction(`approve solution ${sol.id}`, () =>
                            updateWorkspaceSolution(workspace.id, sol.id, { status: 'approved' }),
                          ).then((res) => {
                            if (res) setNotice?.(`Approved solution "${sol.title}". Stage 3 Methodology Design is unlocked.`)
                          })
                        }
                        onReject={sol.status !== 'rejected' ? () => setRejectTarget(sol) : null}
                        approveText="Approve Solution"
                        rejectText="Reject"
                      />
                    )}
                  </div>
                </DevelopmentCard>
              )})}
              </div>
              {copilotSol && (
                <div className="@5xl:sticky @5xl:top-4">
                  <ResearchCopilotPanel
                    workspaceId={workspace.id}
                    artifactType="solution_design"
                    candidate={copilotSol}
                    readOnly={readOnly}
                    onClose={() => setCopilotSolId(null)}
                    onWorkspaceUpdated={onWorkspaceUpdated}
                    onRefreshWorkspace={refreshWorkspace}
                    onNotice={setNotice}
                  />
                </div>
              )}
            </div>
          )}
        </>
      )}

      {editTarget && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <form onSubmit={handleSaveEdit} className="ws-modal max-h-[85vh] w-full max-w-2xl overflow-y-auto p-5 ws-scrollbar space-y-3">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                  <Pencil size={14} /> Edit Solution Design
                </h3>
                <button type="button" onClick={() => setEditTarget(null)} className="ws-btn-ghost !min-h-7 !px-1.5"><X size={14} /></button>
              </div>
              <label className="block space-y-1">
                <span className="ws-label">Title *</span>
                <input required value={editDraft.title} onChange={(e) => setEditDraft((d) => ({ ...d, title: e.target.value }))} className="ws-input text-xs" />
              </label>
              <div className="grid gap-3 @xl:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">Strategy</span>
                  <select value={editDraft.model_strategy} onChange={(e) => setEditDraft((d) => ({ ...d, model_strategy: e.target.value }))} className="ws-select text-xs">
                    <option value="custom_from_scratch">custom_from_scratch</option>
                    <option value="hybrid_architecture">hybrid_architecture</option>
                    <option value="pretrained_adaptation">pretrained_adaptation</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Complexity</span>
                  <select value={editDraft.implementation_complexity} onChange={(e) => setEditDraft((d) => ({ ...d, implementation_complexity: e.target.value }))} className="ws-select text-xs">
                    <option value="low">low</option>
                    <option value="medium">medium</option>
                    <option value="high">high</option>
                  </select>
                </label>
              </div>
              <label className="block space-y-1">
                <span className="ws-label">Proposed Technical Approach *</span>
                <textarea required rows={3} value={editDraft.proposed_approach} onChange={(e) => setEditDraft((d) => ({ ...d, proposed_approach: e.target.value }))} className="ws-textarea text-xs" />
              </label>
              <label className="block space-y-1">
                <span className="ws-label">Technical Reasoning *</span>
                <textarea required rows={3} value={editDraft.technical_reasoning} onChange={(e) => setEditDraft((d) => ({ ...d, technical_reasoning: e.target.value }))} className="ws-textarea text-xs" />
              </label>
              <div className="grid gap-3 @xl:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">Advantages (one per line)</span>
                  <textarea rows={2} value={editDraft.expected_advantages} onChange={(e) => setEditDraft((d) => ({ ...d, expected_advantages: e.target.value }))} className="ws-textarea text-xs" />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Limitations (one per line) *</span>
                  <textarea required rows={2} value={editDraft.limitations} onChange={(e) => setEditDraft((d) => ({ ...d, limitations: e.target.value }))} className="ws-textarea text-xs" />
                </label>
              </div>
              <div className="flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <button type="button" onClick={() => setEditTarget(null)} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
                <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs"><Check size={13} /> Save Solution</button>
              </div>
            </form>
          </div>
        </DialogLayer>
      )}

      <ConfirmationDialog
        open={Boolean(rejectTarget)}
        title="Reject this approach?"
        message={`Reject "${rejectTarget?.title}"? Rejected solutions cannot advance to methodology design; the verified research gap status stays "verified".`}
        confirmLabel="Reject Solution"
        tone="danger"
        requireNote
        noteLabel="Rejection rationale"
        busy={Boolean(busyAction)}
        onClose={() => setRejectTarget(null)}
        onConfirm={(note) => {
          const target = rejectTarget
          setRejectTarget(null)
          runAction(`reject solution ${target.id}`, () =>
            updateWorkspaceSolution(workspace.id, target.id, { status: 'rejected', review_notes: note }),
          ).then((res) => {
            if (res) setNotice?.(`Rejected solution candidate "${target.title}".`)
          })
        }}
      />
    </div>
  )
}
