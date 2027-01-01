import API_BASE_URL from './api'
import { authFetch } from './http'

async function apiJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api${path}`, options)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const err = new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${response.status}).`)
    err.status = response.status
    throw err
  }
  return data
}

const jsonHeaders = { 'Content-Type': 'application/json' }

// ---- Experiments & Config Versions ----
export const listExperiments = (projectId) =>
  apiJson(`/projects/${encodeURIComponent(projectId)}/experiments`)

export const createExperiment = (projectId, payload) =>
  apiJson(`/projects/${encodeURIComponent(projectId)}/experiments`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const getExperiment = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}`)

export const updateExperiment = (experimentId, changes) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify(changes),
  })

export const archiveExperiment = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/archive`, { method: 'POST' })

export const createExperimentConfig = (experimentId, payload) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/configurations`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const listExperimentConfigs = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/configurations`)

export const diffExperimentConfig = (experimentId, versionId, againstVersionId = null) => {
  const q = againstVersionId ? `?against_version_id=${encodeURIComponent(againstVersionId)}` : ''
  return apiJson(`/experiments/${encodeURIComponent(experimentId)}/configurations/${encodeURIComponent(versionId)}/diff${q}`)
}

// ---- Runs & Existing Execution Logs ----
export const submitExperimentRun = (experimentId, payload) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/runs`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const listExperimentRuns = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/runs`)

export const getExperimentRun = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}`)

export const cancelExperimentRun = (runId, reason = 'Cancelled by researcher') =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/cancel`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ reason }),
  })

export const retryExperimentRun = (runId, gpuConfirmed = null) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/retry`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ gpu_confirmed: gpuConfirmed }),
  })

export const getExecutionLogs = (executionId, afterSeq = 0, limit = 100) =>
  apiJson(`/executions/${encodeURIComponent(executionId)}/logs?after_seq=${afterSeq}&limit=${limit}`)

// ---- Metrics, Artifacts, Reproducibility, Lineage & Comparison ----
export const listExperimentMetrics = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/metrics`)

export const listRunMetrics = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/metrics`)

export const recordRunMetric = (runId, payload) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/metrics`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const listRunArtifacts = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/artifacts`)

async function downloadArtifact(path, fallbackName = 'artifact') {
  const response = await authFetch(`${API_BASE_URL}/api${path}`)
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    const err = new Error(typeof data.detail === 'string' ? data.detail : `Artifact download failed (${response.status}).`)
    err.status = response.status
    throw err
  }
  const disposition = response.headers.get('Content-Disposition') || ''
  const match = disposition.match(/filename="([^"]+)"/)
  const filename = match ? match[1] : fallbackName
  const sha256 = response.headers.get('X-Artifact-SHA256') || ''
  const blob = await response.blob()
  return { blob, filename, sha256 }
}

export const downloadRunArtifact = (runId, artifactId, fallbackName) =>
  downloadArtifact(
    `/experiment-runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(artifactId)}/download`,
    fallbackName,
  )

export const downloadExecutionArtifact = (executionId, artifactId, fallbackName) =>
  downloadArtifact(
    `/executions/${encodeURIComponent(executionId)}/artifacts/${encodeURIComponent(artifactId)}/download`,
    fallbackName,
  )

export const getRunReproducibility = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/reproducibility`)

export const verifyRunReproducibility = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/verify-reproducibility`, { method: 'POST' })

export const getExperimentLineage = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/lineage`)

export const addExperimentLineage = (experimentId, payload) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/lineage`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const compareExperiments = (payload) =>
  apiJson('/experiments/compare', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

// ---- Project Source Selectors (Phases 1-5 read helpers) ----
export const listHypotheses = (projectId) => apiJson(`/projects/${encodeURIComponent(projectId)}/hypotheses`)
export const listSolutions = (hypothesisId) => apiJson(`/hypotheses/${encodeURIComponent(hypothesisId)}/solution-designs`)
export const getMethodologyForSolution = (solutionId) => apiJson(`/solution-designs/${encodeURIComponent(solutionId)}/methodology`)
export const listModelDesigns = (projectId) => apiJson(`/projects/${encodeURIComponent(projectId)}/model-designs`)
export const listArchitectureVersions = (designId) => apiJson(`/model-designs/${encodeURIComponent(designId)}/versions`)
export const listCodeProjects = (projectId) => apiJson(`/projects/${encodeURIComponent(projectId)}/code-projects`)
export const listCodeVersions = (codeProjectId) => apiJson(`/code-projects/${encodeURIComponent(codeProjectId)}/versions`)
export const listDatasets = (projectId) => apiJson(`/projects/${encodeURIComponent(projectId)}/datasets`)
export const listDatasetVersions = (datasetId) => apiJson(`/datasets/${encodeURIComponent(datasetId)}/versions`)
export const listDatasetSplits = (versionId) => apiJson(`/dataset-versions/${encodeURIComponent(versionId)}/splits`)
export const listEnvironments = () => apiJson('/environments')
