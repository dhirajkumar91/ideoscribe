import API_BASE_URL from './api'
import { authFetch } from './http'

async function researchJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/v1/research${path}`, options)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item?.msg || JSON.stringify(item)).join('; ')
      : data.detail
    const err = new Error(typeof detail === 'string' && detail ? detail : `Request failed (${response.status}).`)
    err.status = response.status
    throw err
  }
  return data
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
