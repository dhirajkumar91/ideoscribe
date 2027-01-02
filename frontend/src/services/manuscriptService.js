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

export async function downloadManuscriptExport(manuscriptId, exportId, fallbackFilename = 'manuscript.md') {
  const response = await authFetch(
    `${API_BASE_URL}/api/manuscripts/${encodeURIComponent(manuscriptId)}/exports/${encodeURIComponent(exportId)}/download`,
    { method: 'GET' },
  )
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    const msg = typeof data.detail === 'string' ? data.detail : `Download failed (${response.status}).`
    const err = new Error(msg)
    err.status = response.status
    throw err
  }
  const blob = await response.blob()
  const disposition = response.headers.get('Content-Disposition') || ''
  const match = disposition.match(/filename="?([^";]+)"?/i)
  const filename = match?.[1] || fallbackFilename
  const objectUrl = URL.createObjectURL(blob)
  try {
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
  }
  return { filename, size_bytes: blob.size, content_type: blob.type }
}
