import API_BASE_URL from './api'
import { authFetch } from './http'

async function apiJson(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api${path}`, options)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = data?.detail
    const msg = typeof detail === 'string'
      ? detail
      : (detail?.message || `Manuscript request failed (${response.status}).`)
    const err = new Error(msg)
    err.status = response.status
    err.detail = detail
    throw err
  }
  return data
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export const listProjectManuscripts = (projectId) =>
  apiJson(`/projects/${encodeURIComponent(projectId)}/manuscripts`)

export const createManuscript = (projectId, payload) =>
  apiJson(`/projects/${encodeURIComponent(projectId)}/manuscripts`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const getManuscriptBundle = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}`)

export const updateManuscript = (manuscriptId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const refreshManuscriptEvidence = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/evidence/refresh`, { method: 'POST' })

export const getManuscriptEvidence = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/evidence`)

export const generateOutline = (manuscriptId, payload = {}) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/outline/generate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const patchOutline = (manuscriptId, sections) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/outline`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify({ sections }),
  })

export const generateSection = (manuscriptId, sectionId, payload = {}) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/sections/${encodeURIComponent(sectionId)}/generate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const rewriteSection = (manuscriptId, sectionId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/sections/${encodeURIComponent(sectionId)}/rewrite`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const patchSection = (manuscriptId, sectionId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/sections/${encodeURIComponent(sectionId)}`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const validateManuscript = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/validate`, { method: 'POST' })

export const validateCitations = (manuscriptId, payload = {}) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/citations/validate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const patchCitation = (manuscriptId, citationId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/citations/${encodeURIComponent(citationId)}`, {
    method: 'PATCH',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const generateFigure = (manuscriptId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/figures/generate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const generateTable = (manuscriptId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/tables/generate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const compareVersions = (manuscriptId, baseVersionId, targetVersionId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/versions/compare`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ base_version_id: baseVersionId, target_version_id: targetVersionId }),
  })

export const restoreVersion = (manuscriptId, versionId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/versions/${encodeURIComponent(versionId)}/restore`, {
    method: 'POST',
  })

export const approveManuscript = (manuscriptId, payload = {}) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/review/approve`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const rejectManuscript = (manuscriptId, payload = {}) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/review/reject`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const exportManuscript = (manuscriptId, payload) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/export`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

// ---- Gap-to-Paper: research proposal papers written from a verified research gap ----

export const createPaperFromGap = (gapId, payload) =>
  apiJson(`/gaps/${encodeURIComponent(gapId)}/papers`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(payload),
  })

export const listGapPapers = (gapId) =>
  apiJson(`/gaps/${encodeURIComponent(gapId)}/papers`)

// Queues figure/table planning for a finished paper written before figures existed.
export const addPaperFigures = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/paper/add-figures`, { method: 'POST' })

// Runs one generation step (a search, a batch of notes or one section) and returns the job state.
export const advancePaper = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/paper/advance`, { method: 'POST' })

export const retryPaper = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/paper/retry`, { method: 'POST' })

export const pausePaper = (manuscriptId) =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/paper/pause`, { method: 'POST' })

export const regeneratePaperSection = (manuscriptId, sectionId, instruction = '') =>
  apiJson(`/manuscripts/${encodeURIComponent(manuscriptId)}/paper/sections/${encodeURIComponent(sectionId)}/regenerate`, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ instruction }),
  })

// Downloads a completed export through the authenticated API and saves it in the browser.
export async function downloadExport(manuscriptId, exportRecord) {
  const response = await authFetch(
    `${API_BASE_URL}/api/manuscripts/${encodeURIComponent(manuscriptId)}/exports/${encodeURIComponent(exportRecord.id)}/download`,
  )
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Download failed (${response.status}).`)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = exportRecord.filename || `manuscript.${exportRecord.export_format}`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

// One planned figure of a Gap-to-Paper manuscript as an object URL (revoke it when done).
export async function fetchPaperFigureUrl(manuscriptId, figureKey) {
  const response = await authFetch(
    `${API_BASE_URL}/api/manuscripts/${encodeURIComponent(manuscriptId)}/paper/figures/${encodeURIComponent(figureKey)}.png`,
  )
  if (!response.ok) throw new Error(`Could not load the figure (${response.status}).`)
  return URL.createObjectURL(await response.blob())
}

// Download the current, unapproved text as a draft (PDF, DOCX or Markdown). Nothing is recorded.
export async function downloadDraft(manuscriptId, format = 'pdf') {
  const response = await authFetch(
    `${API_BASE_URL}/api/manuscripts/${encodeURIComponent(manuscriptId)}/draft/download?format=${encodeURIComponent(format)}`,
  )
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(typeof data?.detail === 'string' ? data.detail : `Draft download failed (${response.status}).`)
  }
  const disposition = response.headers.get('content-disposition') || ''
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] || `manuscript_DRAFT.${format === 'markdown' ? 'md' : format}`
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
