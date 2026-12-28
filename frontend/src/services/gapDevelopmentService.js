import API_BASE_URL from './api'
import { authFetch } from './http'
import { createSSEParser } from '../utils/projectConversation'

async function parseApiResponse(response) {
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    let message = ''
    let validationErrors = []
    if (Array.isArray(data.detail)) {
      message = data.detail
        .map((item) => {
          const loc = Array.isArray(item?.loc) ? item.loc.slice(1).join('.') : ''
          return loc ? `${loc}: ${item?.msg || 'invalid value'}` : item?.msg || JSON.stringify(item)
        })
        .join('; ')
    } else if (data.detail && typeof data.detail === 'object') {
      validationErrors = Array.isArray(data.detail.validation_errors) ? data.detail.validation_errors : []
      const baseMsg = typeof data.detail.message === 'string' && data.detail.message ? data.detail.message : ''
      const fieldSummary = validationErrors
        .map((item) => {
          const field = item?.field_path || '$'
          const expected = item?.expected || item?.error_type || 'invalid value'
          return `${field}: ${expected}`
        })
        .join('; ')
      message = [baseMsg, fieldSummary].filter(Boolean).join(' — ')
    } else if (typeof data.detail === 'string') {
      message = data.detail
    }
    const err = new Error(message || `Request failed (${response.status}).`)
    err.status = response.status
    err.validationErrors = validationErrors
    throw err
  }
  return data
}

async function researchJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/v1/research${path}`, options)
  return parseApiResponse(response)
}

async function platformJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api${path}`, options)
  return parseApiResponse(response)
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export const startGapDevelopment = (gapId) =>
  researchJson(`/gaps/${encodeURIComponent(gapId)}/development/start`, {
    method: 'POST',
  })

export const getGapDevelopment = (gapId) =>
  researchJson(`/gaps/${encodeURIComponent(gapId)}/development`)

export const listProjectDevelopmentWorkspaces = (projectId) =>
  researchJson(`/projects/${encodeURIComponent(projectId)}/development-workspaces`)

export const getDevelopmentWorkspace = (workspaceId) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}`)

export const transitionDevelopmentStage = (workspaceId, targetStage, note = '') =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/stage`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ target_stage: targetStage, note }),
  })

// Stage 1: Hypotheses
export const createWorkspaceHypotheses = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/hypotheses`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const updateWorkspaceHypothesis = (workspaceId, hypothesisId, patch) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/hypotheses/${encodeURIComponent(hypothesisId)}`,
    {
      method: 'PATCH',
      headers: jsonHeaders,
      body: JSON.stringify(patch),
    },
  )

// Stage 2: Solution Design
export const createWorkspaceSolutions = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/solutions`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const updateWorkspaceSolution = (workspaceId, solutionId, patch) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/solutions/${encodeURIComponent(solutionId)}`,
    {
      method: 'PATCH',
      headers: jsonHeaders,
      body: JSON.stringify(patch),
    },
  )

// Stage 3: Methodology
export const createWorkspaceMethodology = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/methodologies`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const updateWorkspaceMethodology = (workspaceId, methodologyId, patch) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/methodologies/${encodeURIComponent(methodologyId)}`,
    {
      method: 'PATCH',
      headers: jsonHeaders,
      body: JSON.stringify(patch),
    },
  )

// Stage 4: Model Architecture
export const createWorkspaceArchitecture = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/architectures`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const reviewWorkspaceArchitecture = (workspaceId, modelDesignId, payload) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/architectures/${encodeURIComponent(modelDesignId)}/review`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

// Stage 5: Experiment Planning
export const saveWorkspaceExperimentPlan = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/experiment-plan`, {
    method: 'PUT',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

// Stage 6: Code Generation
export const generateWorkspaceCode = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/code`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const approveWorkspaceCode = (workspaceId, codeProjectId, reviewNotes = '') =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/code/${encodeURIComponent(codeProjectId)}/approve`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify({ review_notes: reviewNotes }),
    },
  )

// Stage 7: Experiment Execution & Evaluation
export const createWorkspaceExperiment = (workspaceId, payload) =>
  researchJson(`/development-workspaces/${encodeURIComponent(workspaceId)}/experiments`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const submitWorkspaceExperimentRun = (workspaceId, experimentId, payload) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/experiments/${encodeURIComponent(experimentId)}/runs`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

export const evaluateWorkspaceRun = (workspaceId, runId, payload) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/runs/${encodeURIComponent(runId)}/evaluate`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

// ---- Stage 4: Model Architecture Extended APIs ----
export const listArchitectureComponents = (category = null) => {
  const q = category ? `?category=${encodeURIComponent(category)}` : ''
  return platformJson(`/model-components${q}`)
}

export const patchModelDesign = (modelDesignId, architectureSpec, changeSummary = 'Edited architecture specification') =>
  platformJson(`/model-designs/${encodeURIComponent(modelDesignId)}`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify({ architecture_spec: architectureSpec, change_summary: changeSummary }),
  })

export const validateModelDesign = (modelDesignId) =>
  platformJson(`/model-designs/${encodeURIComponent(modelDesignId)}/validate`, { method: 'POST' })

export const compareModelDesigns = (modelDesignId, otherModelDesignIds) =>
  platformJson(`/model-designs/${encodeURIComponent(modelDesignId)}/compare`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({
      other_model_design_ids: Array.isArray(otherModelDesignIds) ? otherModelDesignIds : [otherModelDesignIds],
    }),
  })

// ---- Stage 5: Datasets, Splits & Environments ----
export const uploadProjectDataset = (projectId, formData) =>
  platformJson(`/projects/${encodeURIComponent(projectId)}/datasets`, {
    method: 'POST',
    body: formData,
  })

export const inspectDataset = (datasetId, payload = {}) =>
  platformJson(`/datasets/${encodeURIComponent(datasetId)}/inspect`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const getDatasetInspection = (datasetId) =>
  platformJson(`/datasets/${encodeURIComponent(datasetId)}/inspection`)

export const validateDatasetVersion = (versionId, targetColumn = null) =>
  platformJson(`/dataset-versions/${encodeURIComponent(versionId)}/validate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ target_column: targetColumn || null }),
  })

export const createDatasetSplit = (versionId, payload) =>
  platformJson(`/dataset-versions/${encodeURIComponent(versionId)}/splits`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const approveDatasetSplit = (splitId) =>
  platformJson(`/dataset-splits/${encodeURIComponent(splitId)}/approve`, { method: 'POST' })

export const checkMethodologyDatasetCompatibility = (methodologyId, versionId, payload = {}) =>
  platformJson(
    `/methodologies/${encodeURIComponent(methodologyId)}/datasets/${encodeURIComponent(versionId)}/compatibility`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

export const detectEnvironment = (payload = {}) =>
  platformJson('/environments/detect', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const createEnvironmentRecord = (payload) =>
  platformJson('/environments', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const validateEnvironment = (environmentId) =>
  platformJson(`/environments/${encodeURIComponent(environmentId)}/validate`, { method: 'POST' })

// ---- Stage 6: Code Files, Validation, Versions & Sandbox Execution ----
export const listCodeFiles = (codeProjectId) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/files`)

export const readCodeFile = (codeProjectId, filePath) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/files/${filePath.split('/').map(encodeURIComponent).join('/')}`)

export const saveCodeFile = (codeProjectId, filePath, content, changeSummary = 'Manual edit from Stage 6 workspace') =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/files/${filePath.split('/').map(encodeURIComponent).join('/')}`, {
    method: 'PUT',
    headers: jsonHeaders,
    body: JSON.stringify({ content, change_summary: changeSummary }),
  })

export const validateCodeProject = (codeProjectId) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/validate`, { method: 'POST' })

export const proposeCodeRepair = (codeProjectId) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/repair-proposal`, { method: 'POST' })

export const listCodeVersions = (codeProjectId) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/versions`)

export const compareCodeVersions = (codeProjectId, baseVersionId, targetVersionId) =>
  platformJson(
    `/code-projects/${encodeURIComponent(codeProjectId)}/versions/${encodeURIComponent(baseVersionId)}/compare?target_version_id=${encodeURIComponent(targetVersionId)}`,
  )

export const restoreCodeVersion = (codeProjectId, versionId) =>
  platformJson(
    `/code-projects/${encodeURIComponent(codeProjectId)}/versions/${encodeURIComponent(versionId)}/restore`,
    { method: 'POST' },
  )

export const getExecutionCapabilities = () => platformJson('/execution-capabilities')

export const submitCodeExecution = (codeProjectId, payload) =>
  platformJson(`/code-projects/${encodeURIComponent(codeProjectId)}/executions`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const getExecutionStatus = (executionId) =>
  platformJson(`/executions/${encodeURIComponent(executionId)}`)

export const listExecutionLogs = (executionId, afterSeq = 0, limit = 150) =>
  platformJson(`/executions/${encodeURIComponent(executionId)}/logs?after_seq=${afterSeq}&limit=${limit}`)

export const listExecutionArtifacts = (executionId) =>
  platformJson(`/executions/${encodeURIComponent(executionId)}/artifacts`)

export const cancelExecutionJob = (executionId, reason = 'Cancelled by researcher') =>
  platformJson(`/executions/${encodeURIComponent(executionId)}/cancel`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ reason }),
  })

// ---- Shared Stage 1-3 AI Research Co-pilot & Versioned Revisions ----
export const getCandidateCopilotSession = (workspaceId, artifactType, artifactId) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/candidates/${encodeURIComponent(artifactType)}/${encodeURIComponent(artifactId)}/copilot`,
  )

export const resetCandidateCopilotSession = (workspaceId, artifactType, artifactId) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/candidates/${encodeURIComponent(artifactType)}/${encodeURIComponent(artifactId)}/copilot/reset`,
    { method: 'POST' },
  )

export const createCandidateRevisionProposal = (workspaceId, artifactType, artifactId, payload = {}) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/candidates/${encodeURIComponent(artifactType)}/${encodeURIComponent(artifactId)}/copilot/revisions`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

export const acceptCandidateRevision = (workspaceId, proposalId, payload = {}) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/revisions/${encodeURIComponent(proposalId)}/accept`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

export const rejectCandidateRevision = (workspaceId, proposalId, payload = {}) =>
  researchJson(
    `/development-workspaces/${encodeURIComponent(workspaceId)}/revisions/${encodeURIComponent(proposalId)}/reject`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
    },
  )

export async function streamCandidateCopilotChat(
  workspaceId,
  artifactType,
  artifactId,
  payload,
  { onEvent, signal } = {},
) {
  const response = await authFetch(
    `${API_BASE_URL}/api/v1/research/development-workspaces/${encodeURIComponent(workspaceId)}/candidates/${encodeURIComponent(artifactType)}/${encodeURIComponent(artifactId)}/copilot/chat`,
    {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(payload),
      signal,
    },
  )

  if (!response.ok) {
    await parseApiResponse(response)
    return
  }

  const reader = response.body?.getReader()
  if (!reader) {
    throw new Error('Streaming response body is unavailable.')
  }

  const decoder = new TextDecoder('utf-8')
  const parser = createSSEParser((eventName, eventData) => {
    onEvent?.(eventName, eventData)
  })

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) {
        parser.push('', true)
        break
      }
      parser.push(decoder.decode(value, { stream: true }), false)
    }
  } finally {
    reader.releaseLock?.()
  }
}
