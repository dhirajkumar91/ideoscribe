export const APPROVAL_CONFIRMATION = {
  title: 'Gap confirmed',
  message:
    'This version of your gap is locked. Next, plan your hypothesis, method and model for it. Only confirmed gaps can move on to planning and building.',
  ctaLabel: 'Start building on this gap',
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

function _sortNewestFirst(items = []) {
  return items
    .map((item, idx) => ({ item, idx }))
    .sort((a, b) => {
      const ta = a.item?.created_at ? Date.parse(a.item.created_at) : NaN
      const tb = b.item?.created_at ? Date.parse(b.item.created_at) : NaN
      if (Number.isFinite(ta) && Number.isFinite(tb) && ta !== tb) return tb - ta
      const va = Number(a.item?.version_number)
      const vb = Number(b.item?.version_number)
      if (Number.isFinite(va) && Number.isFinite(vb) && va !== vb) return vb - va
      return b.idx - a.idx
    })
    .map(({ item }) => item)
}

function _belongsToProject(item, projectId) {
  if (!item) return false
  if (!projectId || !item.project_id) return true
  return String(item.project_id) === String(projectId)
}

function _isCodeVersionValid(version, codeProject) {
  if (!version?.id || !codeProject?.id) return { ok: false, reason: 'Code generation version is missing.' }
  if (version.code_project_id && String(version.code_project_id) !== String(codeProject.id)) {
    return {
      ok: false,
      reason: `Selected code version (${version.id.slice(0, 8)}) belongs to a different code project.`,
    }
  }
  if (version.status === 'proposed' || version.is_approved === false) {
    return {
      ok: false,
      reason: `Code version v${version.version_number || '?'} on "${codeProject.name || codeProject.id.slice(0, 8)}" is not approved.`,
    }
  }
  const vr = version.validation_report
  if (vr && typeof vr === 'object' && Object.keys(vr).length > 0) {
    if (vr.valid === false || (Array.isArray(vr.errors) && vr.errors.length > 0)) {
      return {
        ok: false,
        reason: `Code version v${version.version_number || '?'} failed static validation.`,
      }
    }
  } else if (['invalid', 'failed'].includes(String(codeProject.validation_status || '').toLowerCase())) {
    return {
      ok: false,
      reason: `Code project "${codeProject.name || codeProject.id.slice(0, 8)}" failed static validation.`,
    }
  }
  return { ok: true, reason: '' }
}

/**
 * Resolve consistent Stage 7 experiment bindings from workspace selections.
 * Never combines a code project ID from one project with a code version ID from another.
 */
export function resolveStage7ExperimentBinding({
  workspace = null,
  approvedModels = [],
  approvedCodeProjects = [],
  allCodeProjects = null,
} = {}) {
  const projectId = workspace?.project_id || null
  const warnings = []
  let error = ''

  // 1. Model design: prefer workspace.selected_model_design_id (must belong to project & be approved)
  const eligibleModels = approvedModels.filter(
    (m) => m?.review_status === 'approved' && _belongsToProject(m, projectId),
  )
  let modelDesign = null
  if (workspace?.selected_model_design_id) {
    modelDesign = eligibleModels.find((m) => m.id === workspace.selected_model_design_id) || null
    if (!modelDesign && eligibleModels.length > 0) {
      warnings.push('Workspace selected model design is unavailable or unapproved; falling back to the newest approved model design.')
    }
  }
  if (!modelDesign) {
    modelDesign = _sortNewestFirst(eligibleModels)[0] || null
  }

  let architectureVersionId = null
  if (modelDesign) {
    const modelVersions = Array.isArray(modelDesign.versions) ? modelDesign.versions : []
    if (workspace?.selected_architecture_version_id) {
      const matchedArch = modelVersions.find((v) => v.id === workspace.selected_architecture_version_id)
      if (matchedArch || modelVersions.length === 0) {
        architectureVersionId = workspace.selected_architecture_version_id
      } else {
        const newestArch = _sortNewestFirst(modelVersions)[0]
        architectureVersionId = newestArch?.id || modelDesign.latest_version_id || null
      }
    } else {
      const newestArch = _sortNewestFirst(modelVersions)[0]
      architectureVersionId = newestArch?.id || modelDesign.latest_version_id || null
    }
  }

  // 2. Code project: prefer workspace.selected_code_project_id; otherwise newest approved project with a valid approved version
  const eligibleCodeProjects = approvedCodeProjects.filter(
    (c) => c?.review_status === 'approved' && _belongsToProject(c, projectId),
  )
  const allProjectsPool = Array.isArray(allCodeProjects) && allCodeProjects.length > 0 ? allCodeProjects : approvedCodeProjects

  const findNewestValidVersion = (cp) => {
    const vers = _sortNewestFirst(Array.isArray(cp?.versions) ? cp.versions : [])
    return vers.find((v) => _isCodeVersionValid(v, cp).ok) || null
  }

  let codeProject = null
  let usedProjectFallback = false
  if (workspace?.selected_code_project_id) {
    const selected = eligibleCodeProjects.find((c) => c.id === workspace.selected_code_project_id) || null
    if (selected) {
      codeProject = selected
    } else {
      usedProjectFallback = true
      warnings.push('Workspace selected code project is unavailable or unapproved; falling back to the newest approved code project.')
    }
  }
  if (!codeProject) {
    const newestFirst = _sortNewestFirst(eligibleCodeProjects)
    codeProject = newestFirst.find((cp) => Boolean(findNewestValidVersion(cp))) || newestFirst[0] || null
  }

  // 3. Code version: resolved STRICTLY from the selected codeProject
  let codeVersion = null
  if (codeProject) {
    const projectVersions = Array.isArray(codeProject.versions) ? codeProject.versions : []
    const wsVersionId = workspace?.selected_code_version_id || null

    if (wsVersionId) {
      const inSelectedProject = projectVersions.find((v) => v.id === wsVersionId) || null
      if (inSelectedProject) {
        const check = _isCodeVersionValid(inSelectedProject, codeProject)
        if (check.ok) {
          codeVersion = inSelectedProject
        } else {
          error = check.reason
        }
      } else {
        // Check whether workspace.selected_code_version_id belongs to a DIFFERENT code project
        const owningProject = allProjectsPool.find(
          (cp) => cp.id !== codeProject.id && Array.isArray(cp.versions) && cp.versions.some((v) => v.id === wsVersionId),
        )
        if (owningProject) {
          if (usedProjectFallback) {
            error = `Workspace selected code project is unavailable/unapproved, and selected version (${wsVersionId.slice(0, 8)}) belongs to a different project (${owningProject.id.slice(0, 8)}). Approve a matching code project and version in Stage 6.`
          } else {
            error = `Selected code version (${wsVersionId.slice(0, 8)}) belongs to a different code project (${owningProject.id.slice(0, 8)}) than "${codeProject.name || codeProject.id.slice(0, 8)}". Select a matching project and version in Stage 6.`
          }
        } else if (projectVersions.length > 0) {
          error = `Selected code version (${wsVersionId.slice(0, 8)}) was not found in "${codeProject.name || codeProject.id.slice(0, 8)}".`
        } else if (codeProject.latest_version_id && codeProject.latest_version_id === wsVersionId) {
          codeVersion = { id: wsVersionId, code_project_id: codeProject.id, is_approved: true }
        } else {
          error = `Selected code version (${wsVersionId.slice(0, 8)}) does not match the selected code project.`
        }
      }
    } else {
      const newestValid = findNewestValidVersion(codeProject)
      if (newestValid) {
        codeVersion = newestValid
      } else if (projectVersions.length > 0) {
        const firstCheck = _isCodeVersionValid(_sortNewestFirst(projectVersions)[0], codeProject)
        error = firstCheck.reason || 'Selected code project has no approved version that passed static validation.'
      } else if (codeProject.latest_version_id) {
        const syntheticVer = {
          id: codeProject.latest_version_id,
          code_project_id: codeProject.id,
          is_approved: codeProject.review_status === 'approved',
        }
        const check = _isCodeVersionValid(syntheticVer, codeProject)
        if (check.ok) {
          codeVersion = syntheticVer
        } else {
          error = check.reason
        }
      } else {
        error = 'Selected code project has no available approved code generation version.'
      }
    }
  } else {
    error = 'No approved code project is available for this research project.'
  }

  // Final consistency guard: never allow mismatched project/version pair
  if (!error && codeProject && codeVersion?.code_project_id && String(codeVersion.code_project_id) !== String(codeProject.id)) {
    error = 'Resolved code project and code generation version do not match.'
  }

  return {
    modelDesign,
    architectureVersionId,
    codeProject,
    codeVersion,
    warnings,
    error,
    valid: Boolean(!error && modelDesign && codeProject && codeVersion?.id),
  }
}

/**
 * Build the strict ExperimentRunSubmitInput payload for Stage 7 run dispatch.
 * Never emits top-level `execution_type`; backend derives it from the persisted config snapshot.
 */
export function buildExperimentRunDispatchPayload(
  experiment,
  {
    approvedForExecution = false,
    gpuConfirmed = false,
    notes = '',
    executionOverrides = {},
  } = {},
) {
  return {
    config_version_id: experiment?.current_config_version_id || null,
    approved_for_execution: Boolean(approvedForExecution),
    gpu_confirmed: Boolean(gpuConfirmed),
    notes: typeof notes === 'string' ? notes.trim() : '',
    execution_overrides:
      executionOverrides && typeof executionOverrides === 'object' && !Array.isArray(executionOverrides)
        ? { ...executionOverrides }
        : {},
  }
}
