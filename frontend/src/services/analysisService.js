import API_BASE_URL from './api'
import { authFetch } from './http'

async function postFiles(path, files, config) {
  const body = new FormData()
  const fieldName = path === 'paper-analysis' ? 'file' : 'files'
  files.forEach((file) => body.append(fieldName, file))
  if (config) body.append('config', JSON.stringify(config))
  const response = await authFetch(`${API_BASE_URL}/api/v1/quick-tools/${path}`, {
    method: 'POST',
    body,
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || `Analysis request failed (${response.status}).`)
  return data
}

export const analyzePaper = (file) => postFiles('paper-analysis', [file])
export const analyzeResearchGaps = (files, config) => postFiles('research-gap', files, config)
export const analyzeAcrossPapers = (files) => postFiles('cross-paper-analysis', files)
