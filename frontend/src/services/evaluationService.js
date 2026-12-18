import API_BASE_URL from './api'
import { authFetch } from './http'

async function apiJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api${path}`, options)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const err = new Error(typeof data.detail === 'string' ? data.detail : `Evaluation request failed (${response.status}).`)
    err.status = response.status
    throw err
  }
  return data
}

const jsonHeaders = { 'Content-Type': 'application/json' }

// ---- Evaluation Engine ----
export const evaluateExperimentRun = (runId, payload) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/evaluations`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const listRunEvaluations = (runId) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/evaluations`)

export const getEvaluation = (evaluationId) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}`)

export const verifyEvaluation = (evaluationId) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/verify`, { method: 'POST' })

// ---- Comparison & Statistical Analysis ----
export const compareEvaluations = (payload) =>
  apiJson('/evaluations/compare', { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const listEvaluationComparisons = (evaluationId) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/comparisons`)

export const runStatisticalAnalysis = (evaluationId, payload) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/statistical-analysis`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const getStatisticalAnalysis = (analysisId) =>
  apiJson(`/statistical-analyses/${encodeURIComponent(analysisId)}`)

// ---- Ablation, Error & Robustness ----
export const createAblationStudy = (experimentId, payload) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/ablation-studies`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const listAblationStudies = (experimentId) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/ablation-studies`)

export const runErrorAnalysis = (evaluationId, payload = {}) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/error-analysis`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const getErrorAnalysis = (reportId) =>
  apiJson(`/error-analysis/${encodeURIComponent(reportId)}`)

export const createRobustnessEvaluation = (runId, payload) =>
  apiJson(`/experiment-runs/${encodeURIComponent(runId)}/robustness-evaluations`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const listRobustnessEvaluations = (evaluationId) =>
  apiJson(`/robustness-evaluations/${encodeURIComponent(evaluationId)}`)

// ---- HPO & Proposals ----
export const createOptimizationStudy = (experimentId, payload) =>
  apiJson(`/experiments/${encodeURIComponent(experimentId)}/optimization-studies`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const getOptimizationStudy = (studyId) =>
  apiJson(`/optimization-studies/${encodeURIComponent(studyId)}`)

export const approveOptimizationStudy = (studyId, payload) =>
  apiJson(`/optimization-studies/${encodeURIComponent(studyId)}/approve`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const cancelOptimizationStudy = (studyId) =>
  apiJson(`/optimization-studies/${encodeURIComponent(studyId)}/cancel`, { method: 'POST' })

export const listOptimizationTrials = (studyId) =>
  apiJson(`/optimization-studies/${encodeURIComponent(studyId)}/trials`)

export const createOptimizationProposal = (evaluationId, payload) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/optimization-proposals`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify(payload) })

export const listOptimizationProposals = (evaluationId) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/optimization-proposals`)

export const approveOptimizationProposal = (proposalId, notes = '') =>
  apiJson(`/optimization-proposals/${encodeURIComponent(proposalId)}/approve`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify({ notes, create_new_experiment_config: true }) })

export const rejectOptimizationProposal = (proposalId, notes = '') =>
  apiJson(`/optimization-proposals/${encodeURIComponent(proposalId)}/reject`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify({ notes, create_new_experiment_config: false }) })

// ---- Reports ----
export const getEvaluationReport = (evaluationId) =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/report`)

export const exportEvaluationReport = (evaluationId, format = 'json') =>
  apiJson(`/evaluations/${encodeURIComponent(evaluationId)}/report/export`, { method: 'POST', headers: jsonHeaders, body: JSON.stringify({ format }) })
