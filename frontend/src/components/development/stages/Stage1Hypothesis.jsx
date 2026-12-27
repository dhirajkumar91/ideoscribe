import { useMemo, useState } from 'react'
import {
  CheckCircle2,
  Eye,
  LoaderCircle,
  MessageSquareText,
  Pencil,
  Plus,
  ShieldCheck,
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
  createWorkspaceHypotheses,
  updateWorkspaceHypothesis,
} from '../../../services/gapDevelopmentService'

function splitLines(text) {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
}

function splitVars(variables = []) {
  const independent = []
  const dependent = []
  const other = []
  for (const item of variables) {
    if (!item) continue
    if (typeof item === 'string') {
      other.push({ name: item, metric: '' })
      continue
    }
    const role = String(item.role || '').toLowerCase()
    if (role.includes('indep')) independent.push(item)
    else if (role.includes('dep')) dependent.push(item)
    else other.push(item)
  }
  return { independent, dependent, other }
}

export default function Stage1Hypothesis({
  workspace,
  snapMeta,
  hypotheses = [],
  readOnly = false,
  busyAction = '',
  runAction,
  onWorkspaceUpdated,
  refreshWorkspace,
  setNotice,
}) {
  const [formOpen, setFormOpen] = useState(false)
  const [formMode, setFormMode] = useState('generate')
  const [genCount, setGenCount] = useState(2)
  const [genFocus, setGenFocus] = useState('')

  const [title, setTitle] = useState('')
  const [problem, setProblem] = useState('')
  const [statement, setStatement] = useState('')
  const [outcome, setOutcome] = useState('')
  const [indepVar, setIndepVar] = useState('')
  const [depVar, setDepVar] = useState('')
  const [assumptions, setAssumptions] = useState('')
  const [criteria, setCriteria] = useState('')

  const [detailHyp, setDetailHyp] = useState(null)
  const [editHyp, setEditHyp] = useState(null)
  const [editDraft, setEditDraft] = useState({})
  const [rejectTarget, setRejectTarget] = useState(null)
  const [copilotHypId, setCopilotHypId] = useState(null)

  const copilotHyp = useMemo(
    () => hypotheses.find((h) => h.id === copilotHypId) || null,
    [hypotheses, copilotHypId],
  )

  const approvedCount = useMemo(
    () => hypotheses.filter((h) => h.status === 'approved').length,
    [hypotheses],
  )
  const proposedCount = useMemo(
    () => hypotheses.filter((h) => h.status === 'proposed').length,
    [hypotheses],
  )

  const openEditModal = (hyp) => {
    const vars = splitVars(hyp.measurable_variables)
    setEditHyp(hyp)
    setEditDraft({
      title: hyp.title || '',
      problem_statement: hyp.problem_statement || '',
      hypothesis_statement: hyp.hypothesis_statement || '',
      expected_outcome: hyp.expected_outcome || '',
      indep_var: vars.independent.map((v) => v.name).join(', '),
      dep_var: vars.dependent.map((v) => v.name).join(', '),
      assumptions: (hyp.assumptions || []).join('\n'),
      validation_criteria: (hyp.validation_criteria || []).join('\n'),
    })
  }

  const handleCreateManual = (e) => {
    e.preventDefault()
    const payload = {
      mode: 'manual',
      title: title.trim(),
      problem_statement: problem.trim() || snapMeta.description,
      hypothesis_statement: statement.trim(),
      expected_outcome: outcome.trim(),
      measurable_variables: [
        ...(indepVar.trim() ? [{ name: indepVar.trim(), role: 'independent', metric: 'configured' }] : []),
        ...(depVar.trim() ? [{ name: depVar.trim(), role: 'dependent', metric: 'evaluation' }] : []),
      ],
      assumptions: splitLines(assumptions),
      validation_criteria: splitLines(criteria),
    }
    runAction('create hypothesis', () => createWorkspaceHypotheses(workspace.id, payload)).then((res) => {
      if (res) {
        setTitle('')
        setProblem('')
        setStatement('')
        setOutcome('')
        setIndepVar('')
        setDepVar('')
        setAssumptions('')
        setCriteria('')
        setFormOpen(false)
        setNotice?.('Saved manual hypothesis as proposed. Review and approve it to unlock Solution Design.')
      }
    })
  }

  const handleGenerate = () => {
    const key = `hyp-${workspace.id}-${genCount}-${Date.now()}`
    runAction('generate hypotheses', () =>
      createWorkspaceHypotheses(workspace.id, {
        mode: 'generate',
        count: genCount,
        idempotency_key: key,
        ...(genFocus.trim() ? { focus_note: genFocus.trim() } : {}),
      }),
    ).then((res) => {
      if (res) {
        setFormOpen(false)
        setNotice?.(
          `Generated ${(res.hypotheses || []).length} candidate hypothesis proposals from frozen snapshot ${snapMeta.snapshotVersion}. Explicit approval is required.`,
        )
      }
    })
  }

  const handleSaveEdit = (e) => {
    e.preventDefault()
    if (!editHyp) return
    const patch = {
      title: editDraft.title.trim(),
      problem_statement: editDraft.problem_statement.trim(),
      hypothesis_statement: editDraft.hypothesis_statement.trim(),
      expected_outcome: editDraft.expected_outcome.trim(),
      measurable_variables: [
        ...(editDraft.indep_var?.trim()
          ? [{ name: editDraft.indep_var.trim(), role: 'independent', metric: 'configured' }]
          : []),
        ...(editDraft.dep_var?.trim()
          ? [{ name: editDraft.dep_var.trim(), role: 'dependent', metric: 'evaluation' }]
          : []),
      ],
      assumptions: splitLines(editDraft.assumptions),
      validation_criteria: splitLines(editDraft.validation_criteria),
    }
    runAction(`edit hypothesis ${editHyp.id}`, () =>
      updateWorkspaceHypothesis(workspace.id, editHyp.id, patch),
    ).then((res) => {
      if (res) {
        setEditHyp(null)
        setNotice?.('Updated hypothesis specification.')
      }
    })
  }

  return (
    <div className="space-y-4">
      <StageHeader
        stageNumber={1}
        title="Hypotheses: what do you expect to find?"
        description="A hypothesis is a claim your experiments can prove or disprove. The AI drafts them from your confirmed gap; nothing is used until you approve it."
        status={approvedCount > 0 ? 'approved' : hypotheses.length > 0 ? 'in_progress' : 'not_started'}
        metrics={
          <div className="flex items-center gap-2">
            <MetricCard label="Hypotheses" value={hypotheses.length} />
            <MetricCard label="Approved" value={approvedCount} accent={approvedCount > 0 ? '#10b981' : undefined} />
            <MetricCard label="Waiting for review" value={proposedCount} />
          </div>
        }
        actions={
          !readOnly && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => {
                  setFormMode('generate')
                  setFormOpen((v) => !v || formMode !== 'generate')
                }}
                className="ws-btn-primary px-3.5 py-2 text-xs"
              >
                {busyAction === 'generate hypotheses' ? <LoaderCircle size={13} className="animate-spin" /> : <Sparkles size={13} />}
                Generate hypotheses
              </button>
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => {
                  setFormMode('manual')
                  setFormOpen((v) => !v || formMode !== 'manual')
                }}
                className="ws-btn-secondary px-3 py-2 text-xs"
              >
                <Plus size={13} /> Create Manually
              </button>
            </div>
          )
        }
      />

      {!readOnly && formOpen && (
        <DevelopmentCard
          title={formMode === 'generate' ? 'AI Hypothesis Proposal Generator' : 'New Manual Hypothesis'}
          subtitle={
            formMode === 'generate'
              ? `Prompts using immutable snapshot ${snapMeta.snapshotVersion} (${snapMeta.snapshotId.slice(0, 8)}...)`
              : 'All manual hypotheses start as proposed and retain snapshot provenance.'
          }
          actions={
            <button type="button" onClick={() => setFormOpen(false)} className="ws-btn-ghost !min-h-7 px-2 text-xs">
              <X size={13} />
            </button>
          }
        >
          {formMode === 'generate' ? (
            <div className="grid gap-4 @2xl:grid-cols-3">
              <label className="space-y-1">
                <span className="ws-label">Number of Hypotheses</span>
                <select
                  value={genCount}
                  onChange={(e) => setGenCount(Number(e.target.value))}
                  className="ws-select text-xs"
                >
                  <option value={1}>1 candidate</option>
                  <option value={2}>2 candidates (Recommended)</option>
                  <option value={3}>3 candidates</option>
                  <option value={4}>4 candidates</option>
                </select>
              </label>
              <label className="space-y-1 @2xl:col-span-2">
                <span className="ws-label">Anything to focus on? (optional)</span>
                <input
                  value={genFocus}
                  onChange={(e) => setGenFocus(e.target.value)}
                  className="ws-input text-xs"
                  placeholder="e.g., Focus on cross-speaker acoustic invariance under dysarthric speech"
                />
              </label>
              <div className="@2xl:col-span-3 flex items-center justify-between gap-3 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <span className="text-[11px] ws-muted">
                  Generated proposals require explicit researcher approval before unlocking Stage 2.
                </span>
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={handleGenerate}
                  className="ws-btn-primary px-4 py-2 text-xs"
                >
                  {busyAction === 'generate hypotheses' ? <LoaderCircle size={13} className="animate-spin" /> : <Sparkles size={13} />}
                  Generate
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleCreateManual} className="grid gap-3 @2xl:grid-cols-2">
              <label className="space-y-1 @2xl:col-span-2">
                <span className="ws-label">Hypothesis Title *</span>
                <input required value={title} onChange={(e) => setTitle(e.target.value)} className="ws-input text-xs" placeholder="e.g., Trainable Scattering Filterbanks Reduce Cross-Corpus WER" />
              </label>
              <label className="space-y-1 @2xl:col-span-2">
                <span className="ws-label">Testable Hypothesis Statement *</span>
                <textarea required rows={2} value={statement} onChange={(e) => setStatement(e.target.value)} className="ws-textarea text-xs" placeholder="Replacing static Mel filterbanks with learnable modulation filters reduces cross-speaker WER variance." />
              </label>
              <label className="space-y-1">
                <span className="ws-label">Problem and why it matters</span>
                <textarea rows={2} value={problem} onChange={(e) => setProblem(e.target.value)} className="ws-textarea text-xs" placeholder={snapMeta.description || 'Why current approaches fail...'} />
              </label>
              <label className="space-y-1">
                <span className="ws-label">Expected Measurable Outcome *</span>
                <textarea required rows={2} value={outcome} onChange={(e) => setOutcome(e.target.value)} className="ws-textarea text-xs" placeholder="Lower unseen-speaker WER by >= 8% relative with p < 0.05." />
              </label>
              <label className="space-y-1">
                <span className="ws-label">What you change (independent variable)</span>
                <input value={indepVar} onChange={(e) => setIndepVar(e.target.value)} className="ws-input text-xs" placeholder="Acoustic frontend architecture" />
              </label>
              <label className="space-y-1">
                <span className="ws-label">What you measure (dependent variable)</span>
                <input value={depVar} onChange={(e) => setDepVar(e.target.value)} className="ws-input text-xs" placeholder="Unseen-speaker Word Error Rate (WER)" />
              </label>
              <label className="space-y-1">
                <span className="ws-label">Assumptions (one per line)</span>
                <textarea rows={2} value={assumptions} onChange={(e) => setAssumptions(e.target.value)} className="ws-textarea text-xs" placeholder="16kHz input audio&#10;Speaker-disjoint split" />
              </label>
              <label className="space-y-1">
                <span className="ws-label">Falsifiable Predictions / Validation Criteria *</span>
                <textarea required rows={2} value={criteria} onChange={(e) => setCriteria(e.target.value)} className="ws-textarea text-xs" placeholder="Gain disappears when modulation phase is randomized&#10;Paired bootstrap p < 0.05 across speakers" />
              </label>
              <div className="@2xl:col-span-2 flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <button type="button" onClick={() => setFormOpen(false)} className="ws-btn-secondary px-3 py-1.5 text-xs">
                  Cancel
                </button>
                <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs">
                  <Plus size={13} /> Save Proposed Hypothesis
                </button>
              </div>
            </form>
          )}
        </DevelopmentCard>
      )}

      {hypotheses.length === 0 ? (
        <EmptyState
          icon={Sparkles}
          title="No hypotheses yet"
          description="Click “Generate hypotheses” to get AI drafts based on your confirmed gap, or write your own."
          action={
            !readOnly && (
              <div className="flex flex-wrap justify-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setFormMode('generate')
                    setFormOpen(true)
                  }}
                  className="ws-btn-primary px-4 py-2 text-xs"
                >
                  <Sparkles size={13} /> Generate hypotheses
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setFormMode('manual')
                    setFormOpen(true)
                  }}
                  className="ws-btn-secondary px-4 py-2 text-xs"
                >
                  <Plus size={13} /> Create Manually
                </button>
              </div>
            )
          }
        />
      ) : (
        <div className={copilotHyp ? 'grid items-start gap-5 @5xl:grid-cols-[minmax(0,1.15fr)_minmax(390px,1fr)]' : ''}>
          <div className={`grid gap-4 ${copilotHyp ? 'grid-cols-1' : '@4xl:grid-cols-2'}`}>
          {hypotheses.map((hyp) => {
            const { independent, dependent, other } = splitVars(hyp.measurable_variables)
            const isCopilotOpen = copilotHyp?.id === hyp.id
            return (
              <DevelopmentCard
                key={hyp.id}
                title={hyp.title}
                badge={
                  <div className="flex items-center gap-1.5">
                    <span className="rounded border px-1.5 py-0.5 font-mono text-[10px] text-cyan-300" style={{ borderColor: 'rgba(6, 182, 212, 0.35)', background: 'rgba(6, 182, 212, 0.08)' }}>
                      v{hyp.version || 1}
                    </span>
                    <StatusBadge status={hyp.status} />
                  </div>
                }
                subtitle={
                  hyp.finalized_snapshot_id
                    ? `Bound to Snapshot ${snapMeta.snapshotVersion} (${hyp.finalized_snapshot_id.slice(0, 8)}...)`
                    : 'Snapshot provenance recorded'
                }
                actions={
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setCopilotHypId(isCopilotOpen ? null : hyp.id)}
                      className={`!min-h-7 px-2.5 text-[11px] inline-flex items-center gap-1 rounded-md border transition ${
                        isCopilotOpen ? 'font-medium' : 'ws-btn-secondary'
                      }`}
                      style={
                        isCopilotOpen
                          ? { borderColor: 'var(--ws-accent-border)', background: 'var(--ws-accent-soft)', color: 'var(--ws-accent)' }
                          : undefined
                      }
                      title="Discuss and refine this hypothesis with the AI"
                    >
                      <MessageSquareText size={12} /> {isCopilotOpen ? 'Co-pilot Open' : 'Discuss with AI'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDetailHyp(hyp)}
                      className="ws-btn-ghost !min-h-7 px-2 text-[11px]"
                      title="See the full hypothesis and its variables"
                    >
                      <Eye size={12} /> Details
                    </button>
                    {!readOnly && (
                      <ActionMenu
                        items={[
                          { label: 'Edit Hypothesis', onClick: () => openEditModal(hyp) },
                          {
                            label: 'Regenerate Proposal',
                            disabled: Boolean(busyAction),
                            onClick: () =>
                              runAction('regenerate hypothesis', () =>
                                createWorkspaceHypotheses(workspace.id, {
                                  mode: 'generate',
                                  count: 1,
                                  idempotency_key: `regen-${hyp.id}-${Date.now()}`,
                                }),
                              ),
                          },
                          ...(hyp.status !== 'rejected'
                            ? [{ label: 'Reject Proposal', tone: 'danger', onClick: () => setRejectTarget(hyp) }]
                            : []),
                        ]}
                      />
                    )}
                  </div>
                }
              >
                <div className="space-y-3 text-xs">
                  <div>
                    <div className="text-[11px] font-medium ws-muted">Hypothesis Statement</div>
                    <p className="mt-0.5 leading-relaxed ws-title">{hyp.hypothesis_statement}</p>
                  </div>

                  <div>
                    <div className="text-[11px] font-medium ws-muted">Problem and why it matters</div>
                    <p className="mt-0.5 leading-relaxed ws-muted">{hyp.problem_statement}</p>
                  </div>

                  <div className="grid gap-2.5 @xl:grid-cols-2">
                    <div className="ws-card-inset p-2.5">
                      <div className="text-[10px] font-medium uppercase tracking-wider ws-subtle-text">
                        Independent Variables
                      </div>
                      <p className="mt-1 text-xs ws-title">
                        {independent.length ? independent.map((v) => v.name).join(', ') : other[0]?.name || '—'}
                      </p>
                    </div>
                    <div className="ws-card-inset p-2.5">
                      <div className="text-[10px] font-medium uppercase tracking-wider ws-subtle-text">
                        Dependent Variables
                      </div>
                      <p className="mt-1 text-xs ws-title">
                        {dependent.length ? dependent.map((v) => v.name).join(', ') : other[1]?.name || '—'}
                      </p>
                    </div>
                  </div>

                  <div>
                    <div className="text-[11px] font-medium ws-muted">Expected Outcome</div>
                    <p className="mt-0.5 ws-title">{hyp.expected_outcome}</p>
                  </div>

                  {(hyp.validation_criteria || []).length > 0 && (
                    <div>
                      <div className="text-[11px] font-medium ws-muted">How we’ll know if it’s true</div>
                      <ul className="mt-1 list-disc space-y-0.5 pl-4 ws-muted">
                        {hyp.validation_criteria.slice(0, 3).map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {!readOnly && (
                    <ApprovalPanel
                      status={hyp.status}
                      note={hyp.review_notes}
                      busy={Boolean(busyAction)}
                      onApprove={() =>
                        runAction(`approve hypothesis ${hyp.id}`, () =>
                          updateWorkspaceHypothesis(workspace.id, hyp.id, { status: 'approved' }),
                        ).then((res) => {
                          if (res) setNotice?.(`Approved hypothesis "${hyp.title}". Stage 2 Solution Design is unlocked.`)
                        })
                      }
                      onReject={hyp.status !== 'rejected' ? () => setRejectTarget(hyp) : null}
                      approveText="Approve Hypothesis"
                      rejectText="Reject"
                    />
                  )}
                </div>
              </DevelopmentCard>
            )
          })}
          </div>
          {copilotHyp && (
            <div className="@5xl:sticky @5xl:top-4">
              <ResearchCopilotPanel
                workspaceId={workspace.id}
                artifactType="hypothesis"
                candidate={copilotHyp}
                readOnly={readOnly}
                onClose={() => setCopilotHypId(null)}
                onWorkspaceUpdated={onWorkspaceUpdated}
                onRefreshWorkspace={refreshWorkspace}
                onNotice={setNotice}
              />
            </div>
          )}
        </div>
      )}

      {/* Details Modal */}
      {detailHyp && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <div className="ws-modal max-h-[85vh] w-full max-w-2xl overflow-y-auto p-5 ws-scrollbar">
              <div className="flex items-start justify-between gap-3 border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold ws-title">{detailHyp.title}</h3>
                    <StatusBadge status={detailHyp.status} />
                  </div>
                  <p className="mt-0.5 font-mono text-[11px] ws-subtle-text">
                    ID: {detailHyp.id} · Snapshot: {detailHyp.finalized_snapshot_id || snapMeta.snapshotId}
                  </p>
                </div>
                <button type="button" onClick={() => setDetailHyp(null)} className="ws-btn-ghost !min-h-7 !px-1.5">
                  <X size={14} />
                </button>
              </div>
              <div className="mt-4 space-y-3 text-xs">
                <div>
                  <span className="ws-label">Problem and why it matters</span>
                  <p className="ws-muted leading-relaxed">{detailHyp.problem_statement}</p>
                </div>
                <div>
                  <span className="ws-label">Hypothesis Statement</span>
                  <p className="ws-title leading-relaxed">{detailHyp.hypothesis_statement}</p>
                </div>
                <div>
                  <span className="ws-label">Expected Outcome</span>
                  <p className="ws-title">{detailHyp.expected_outcome}</p>
                </div>
                {(detailHyp.assumptions || []).length > 0 && (
                  <div>
                    <span className="ws-label">Assumptions</span>
                    <ul className="list-disc pl-4 space-y-0.5 ws-muted">
                      {detailHyp.assumptions.map((a, idx) => <li key={idx}>{a}</li>)}
                    </ul>
                  </div>
                )}
                {(detailHyp.validation_criteria || []).length > 0 && (
                  <div>
                    <span className="ws-label">How we’ll know if it’s true</span>
                    <ul className="list-disc pl-4 space-y-0.5 ws-muted">
                      {detailHyp.validation_criteria.map((c, idx) => <li key={idx}>{c}</li>)}
                    </ul>
                  </div>
                )}
                {(detailHyp.version_history || []).length > 0 && (
                  <div>
                    <span className="ws-label">Revision History (Current: v{detailHyp.version || 1})</span>
                    <VersionHistory
                      versions={detailHyp.version_history || []}
                      currentVersion={detailHyp.version || 1}
                    />
                  </div>
                )}
                <div className="pt-2 border-t flex justify-end" style={{ borderColor: 'var(--ws-divider)' }}>
                  <button
                    type="button"
                    onClick={() => {
                      setCopilotHypId(detailHyp.id)
                      setDetailHyp(null)
                    }}
                    className="ws-btn-primary text-xs"
                  >
                    <MessageSquareText size={13} /> Discuss &amp; Refine in Co-pilot
                  </button>
                </div>
                <div className="ws-card-inset p-3 text-[11px] ws-muted">
                  <div className="flex items-center gap-1.5 font-medium ws-title">
                    <ShieldCheck size={13} className="text-emerald-400" /> Provenance &amp; Supporting Evidence
                  </div>
                  <p className="mt-1">
                    Grounded in snapshot {snapMeta.snapshotVersion} ({snapMeta.supportingEvidence.length} supporting / {snapMeta.contradictingEvidence.length} contradicting evidence items).
                    {detailHyp.verification_report_id ? ` Verification Report ID: ${detailHyp.verification_report_id}` : ''}
                  </p>
                </div>
              </div>
            </div>
          </div>
        </DialogLayer>
      )}

      {/* Edit Modal */}
      {editHyp && (
        <DialogLayer>
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
            <form onSubmit={handleSaveEdit} className="ws-modal max-h-[85vh] w-full max-w-2xl overflow-y-auto p-5 ws-scrollbar space-y-3">
              <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <h3 className="flex items-center gap-2 text-sm font-semibold ws-title">
                  <Pencil size={14} /> Edit Hypothesis
                </h3>
                <button type="button" onClick={() => setEditHyp(null)} className="ws-btn-ghost !min-h-7 !px-1.5">
                  <X size={14} />
                </button>
              </div>
              <label className="block space-y-1">
                <span className="ws-label">Title *</span>
                <input required value={editDraft.title} onChange={(e) => setEditDraft((d) => ({ ...d, title: e.target.value }))} className="ws-input text-xs" />
              </label>
              <label className="block space-y-1">
                <span className="ws-label">Hypothesis Statement *</span>
                <textarea required rows={3} value={editDraft.hypothesis_statement} onChange={(e) => setEditDraft((d) => ({ ...d, hypothesis_statement: e.target.value }))} className="ws-textarea text-xs" />
              </label>
              <label className="block space-y-1">
                <span className="ws-label">Problem &amp; Rationale *</span>
                <textarea required rows={2} value={editDraft.problem_statement} onChange={(e) => setEditDraft((d) => ({ ...d, problem_statement: e.target.value }))} className="ws-textarea text-xs" />
              </label>
              <label className="block space-y-1">
                <span className="ws-label">Expected Outcome *</span>
                <textarea required rows={2} value={editDraft.expected_outcome} onChange={(e) => setEditDraft((d) => ({ ...d, expected_outcome: e.target.value }))} className="ws-textarea text-xs" />
              </label>
              <div className="grid gap-3 @xl:grid-cols-2">
                <label className="space-y-1">
                  <span className="ws-label">What you change (independent variable)</span>
                  <input value={editDraft.indep_var} onChange={(e) => setEditDraft((d) => ({ ...d, indep_var: e.target.value }))} className="ws-input text-xs" />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">What you measure (dependent variable)</span>
                  <input value={editDraft.dep_var} onChange={(e) => setEditDraft((d) => ({ ...d, dep_var: e.target.value }))} className="ws-input text-xs" />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Assumptions (one per line)</span>
                  <textarea rows={3} value={editDraft.assumptions} onChange={(e) => setEditDraft((d) => ({ ...d, assumptions: e.target.value }))} className="ws-textarea text-xs" />
                </label>
                <label className="space-y-1">
                  <span className="ws-label">Validation Criteria *</span>
                  <textarea required rows={3} value={editDraft.validation_criteria} onChange={(e) => setEditDraft((d) => ({ ...d, validation_criteria: e.target.value }))} className="ws-textarea text-xs" />
                </label>
              </div>
              <div className="flex justify-end gap-2 border-t pt-3" style={{ borderColor: 'var(--ws-divider)' }}>
                <button type="button" onClick={() => setEditHyp(null)} className="ws-btn-secondary px-3 py-1.5 text-xs">Cancel</button>
                <button type="submit" disabled={Boolean(busyAction)} className="ws-btn-primary px-4 py-1.5 text-xs">
                  <CheckCircle2 size={13} /> Save Changes
                </button>
              </div>
            </form>
          </div>
        </DialogLayer>
      )}

      {/* Reject Proposal Confirmation */}
      <ConfirmationDialog
        open={Boolean(rejectTarget)}
        title="Reject this hypothesis?"
        message={`Reject "${rejectTarget?.title}"? This records a proposal rejection only—your verified research gap remains "verified" and the immutable snapshot is unchanged.`}
        confirmLabel="Reject Proposal"
        tone="danger"
        requireNote
        noteLabel="Reason for rejecting hypothesis proposal"
        busy={Boolean(busyAction)}
        onClose={() => setRejectTarget(null)}
        onConfirm={(note) => {
          const target = rejectTarget
          setRejectTarget(null)
          runAction(`reject hypothesis ${target.id}`, () =>
            updateWorkspaceHypothesis(workspace.id, target.id, { status: 'rejected', review_notes: note }),
          ).then((res) => {
            if (res) setNotice?.(`Rejected proposal "${target.title}". Verified gap status remains verified.`)
          })
        }}
      />
    </div>
  )
}
