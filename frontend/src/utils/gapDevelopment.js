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

export function stageAccessMap(workspace) {
  const artifacts = workspace?.artifacts || {}
  const statuses = workspace?.stage_statuses || {}
  const hasApprovedHyp = (artifacts.hypotheses || []).some((h) => h.status === 'approved')
  const hasApprovedSol = (artifacts.solution_designs || []).some((s) => s.status === 'approved')
  const hasMeth = Boolean((artifacts.methodologies || []).length && workspace?.selected_methodology_id)
  const methCompleted = statuses.methodology === 'completed'
  const hasApprovedModel = (artifacts.model_designs || []).some((m) => m.review_status === 'approved')
  const hasPlan = Boolean(
    workspace?.selected_dataset_version_id &&
      workspace?.selected_dataset_split_id &&
      workspace?.selected_environment_id,
  )
  const hasApprovedCode = (artifacts.code_projects || []).some((c) => c.review_status === 'approved')

  return {
    hypothesis: {
      accessible: true,
      blockedReason: '',
    },
    solution_design: {
      accessible: hasApprovedHyp || statuses.solution_design === 'completed',
      blockedReason: hasApprovedHyp ? '' : 'Approve at least one hypothesis in Stage 1 to unlock Solution Design.',
    },
    methodology: {
      accessible: (hasApprovedHyp && hasApprovedSol) || statuses.methodology === 'completed',
      blockedReason: hasApprovedSol ? '' : 'Approve a solution design in Stage 2 to unlock Methodology Design.',
    },
    architecture: {
      accessible: (hasApprovedSol && (methCompleted || hasMeth)) || statuses.architecture === 'completed',
      blockedReason: methCompleted || hasMeth ? '' : 'Approve the methodology in Stage 3 to unlock Model Architecture.',
    },
    experiment_planning: {
      accessible: hasApprovedModel || statuses.experiment_planning === 'completed',
      blockedReason: hasApprovedModel ? '' : 'Approve a model architecture in Stage 4 to unlock Experiment Planning.',
    },
    implementation: {
      accessible: hasApprovedModel || hasPlan || statuses.implementation === 'completed',
      blockedReason: hasApprovedModel ? '' : 'Approve a model architecture in Stage 4 to generate implementation code.',
    },
    evaluation: {
      accessible: (hasPlan && hasApprovedCode) || (artifacts.experiments || []).length > 0 || statuses.evaluation === 'completed',
      blockedReason: !hasPlan
        ? 'Complete Stage 5 Experiment Planning before launching evaluation experiments.'
        : 'Approve generated implementation code in Stage 6 to run experiments & evaluations.',
    },
  }
}

export function deriveArchitectureReadiness(design, codeProjects = [], executionJobs = []) {
  const val = design?.validation_report || {}
  const specValid = val.valid === true
  const hasErrors = Array.isArray(val.errors) && val.errors.length > 0
  const matchingCodes = codeProjects.filter((c) => c.model_design_id === design?.id)
  const matchingCodeIds = new Set(matchingCodes.map((c) => c.id))
  const matchingJobs = executionJobs.filter((j) => matchingCodeIds.has(j.code_project_id))
  const succeededJob = matchingJobs.find((j) => j.status === 'succeeded')
  const syntheticPassed = matchingJobs.find(
    (j) => j.status === 'succeeded' && (j.execution_type === 'synthetic' || j.execution_type === 'validation'),
  )
  const failedJob = !succeededJob ? matchingJobs.find((j) => j.status === 'failed' || j.status === 'timed_out') : null
  const approvedCode = matchingCodes.find((c) => c.review_status === 'approved')
  const validatedCode = matchingCodes.find((c) => c.validation_status === 'valid' || c.validation_status === 'passed')

  return {
    specificationValidation: hasErrors ? 'failed' : specValid ? 'passed' : 'not_run',
    codeGeneration: approvedCode ? 'approved' : matchingCodes.length ? 'generated' : 'not_run',
    staticCodeCheck: validatedCode ? 'passed' : matchingCodes.length ? 'pending' : 'not_run',
    runtimeInitialization: succeededJob ? 'passed' : failedJob ? 'failed' : 'not_run',
    forwardBackwardPass: syntheticPassed || succeededJob ? 'passed' : failedJob ? 'failed' : 'not_run',
    implementationReadiness:
      specValid && approvedCode && (syntheticPassed || succeededJob)
        ? 'ready'
        : specValid && approvedCode
          ? 'awaiting_sandbox_run'
          : 'spec_only',
  }
}
