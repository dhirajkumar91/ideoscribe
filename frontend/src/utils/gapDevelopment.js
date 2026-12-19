export const APPROVAL_CONFIRMATION = {
  title: 'Research Gap Verified and Approved',
  message:
    'Your research gap has been successfully verified and an immutable snapshot has been created. Only verified research gaps with an approved immutable snapshot can enter hypothesis and model development.',
  ctaLabel: 'Proceed to Research Development',
}

export const DEVELOPMENT_STAGES = [
  { key: 'hypothesis', order: 1, label: 'Hypothesis Generation', shortLabel: 'Hypothesis' },
  { key: 'solution_design', order: 2, label: 'Solution Design', shortLabel: 'Solution' },
  { key: 'methodology', order: 3, label: 'Methodology Design', shortLabel: 'Methodology' },
  { key: 'architecture', order: 4, label: 'Model Architecture', shortLabel: 'Architecture' },
  { key: 'experiment_planning', order: 5, label: 'Experiment Planning', shortLabel: 'Planning' },
  { key: 'implementation', order: 6, label: 'Code & Implementation', shortLabel: 'Code' },
  { key: 'evaluation', order: 7, label: 'Experiment & Evaluation', shortLabel: 'Evaluation' },
]

export function stageProgressSummary(workspace) {
  const statuses = workspace?.stage_statuses || {}
  const completedCount = DEVELOPMENT_STAGES.filter((s) => statuses[s.key] === 'completed').length
  const percent = Math.round((completedCount / DEVELOPMENT_STAGES.length) * 100)
  return {
    completedCount,
    totalCount: DEVELOPMENT_STAGES.length,
    percent,
    currentStage: workspace?.current_stage || 'hypothesis',
    isCompleted: workspace?.status === 'completed' || workspace?.current_stage === 'completed',
  }
}

export function extractSnapshotCardMetadata(workspace) {
  const snap = workspace?.frozen_snapshot || {}
  const live = workspace?.live_gap_state || {}
  return {
    title: snap.title || workspace?.title || 'Verified Research Gap',
    statusBadge: 'Verified',
    snapshotVersion: `v${snap.gap_version_number || 1}`,
    snapshotId: snap.id || workspace?.finalized_snapshot_id || '',
    snapshotDigest: workspace?.snapshot_digest || snap.content_checksum || '',
    approvedAt: snap.approved_at || null,
    approvedBy: snap.approved_by || '',
    description: snap.description || '',
    researchQuestion: snap.research_question || '',
    primaryDimension: snap.primary_dimension || 'general',
    whyItMatters: live.why_it_matters || '',
    supportingEvidence: Array.isArray(snap.supporting_evidence) ? snap.supporting_evidence : [],
    contradictingEvidence: Array.isArray(snap.contradicting_evidence) ? snap.contradicting_evidence : [],
    relatedPapers: Array.isArray(snap.originating_papers) ? snap.originating_papers : [],
    knownLimitations: Array.isArray(snap.known_limitations) ? snap.known_limitations : [],
    unresolvedAssumptions: Array.isArray(snap.unresolved_assumptions) ? snap.unresolved_assumptions : [],
    verificationReports: Array.isArray(workspace?.verification_reports) ? workspace.verification_reports : [],
    isSnapshotActive: live.is_snapshot_active !== false,
    isReopenedOrSuperseded: Boolean(live.is_reopened_or_superseded),
    eligibilityMessage: live.eligibility_message || '',
  }
}

export function validateProvenanceLinkage(artifact, workspace) {
  if (!artifact || !workspace) return false
  const wsSnap = workspace.finalized_snapshot_id
  if (!wsSnap) return false
  if (artifact.finalized_snapshot_id && artifact.finalized_snapshot_id !== wsSnap) return false
  return Boolean(artifact.finalized_snapshot_id || artifact.development_workspace_id === workspace.id)
}
