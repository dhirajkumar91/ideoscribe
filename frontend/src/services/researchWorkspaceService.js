import API_BASE_URL from './api'
import { authFetch } from './http'
import { getToken } from './authToken'
import { buildGeneralConversationPayload, buildProjectConversationPayload, createSSEParser } from '../utils/projectConversation'

async function request(path, options = {}) {
  const response = await authFetch(`${API_BASE_URL}/api/v1/research${path}`, {
    ...options,
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || `Research workspace request failed (${response.status}).`)
  return data
}

export const syncProject = (project) => request('/projects/sync', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ external_id: project.id, name: project.name, description: project.description || '' }),
})

export async function uploadProjectPaper(projectId, file, externalId, onProgress = () => {}) {
  const body = new FormData()
  body.append('external_id', externalId)
  body.append('file', file)
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE_URL}/api/v1/research/projects/${encodeURIComponent(projectId)}/papers`)
    const token = getToken()
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.timeout = 120_000
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100))
    }
    xhr.onload = () => {
      let data = {}
      try { data = JSON.parse(xhr.responseText || '{}') } catch { /* retain a useful HTTP error below */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data)
      else reject(new Error(typeof data.detail === 'string' ? data.detail : `Paper upload failed (${xhr.status}).`))
    }
    xhr.onerror = () => reject(new Error('Network error while uploading this PDF. Check your connection and retry.'))
    xhr.ontimeout = () => reject(new Error('The PDF upload timed out. Check your connection and retry.'))
    xhr.onabort = () => reject(new Error('The PDF upload was cancelled.'))
    // Leave Content-Type unset so the browser supplies the multipart boundary.
    xhr.send(body)
  })
}

export const listProjectPapers = (projectId) => request(`/projects/${encodeURIComponent(projectId)}/papers`)
export const deleteProjectPaper = (projectId, paperId) => request(`/projects/${encodeURIComponent(projectId)}/papers/${encodeURIComponent(paperId)}`, { method: 'DELETE' })
export const analyzeProjectPaper = (projectId, paperId) => request(`/projects/${encodeURIComponent(projectId)}/papers/${encodeURIComponent(paperId)}/analysis`, { method: 'POST' })
export const analyzeProjectGaps = (projectId, paperIds, configuration) => request(`/projects/${encodeURIComponent(projectId)}/gap-analysis`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ paper_ids: paperIds, configuration }),
})
export const compareProjectPapers = (projectId, paperIds) => request(`/projects/${encodeURIComponent(projectId)}/comparison`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ paper_ids: paperIds }),
})
export const listProjectReports = (projectId, type) => request(`/projects/${encodeURIComponent(projectId)}/reports${type ? `?report_type=${encodeURIComponent(type)}` : ''}`)
export const listConversations = (projectId) => request(`/projects/${encodeURIComponent(projectId)}/conversations`)
export const createConversation = (projectId, options = {}) => request(`/projects/${encodeURIComponent(projectId)}/conversations`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(buildProjectConversationPayload(options)),
})
export const getResearchCapabilities = () => request('/capabilities')
export const listGeneralConversations = () => request('/conversations')
export const createGeneralConversation = (title = 'General assistant', options = {}) => request('/conversations', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(buildGeneralConversationPayload(title, options)),
})
export const updateConversation = (conversationId, changes) => request(`/conversations/${encodeURIComponent(conversationId)}`, {
  method: 'PATCH', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(changes),
})
export const getMessages = (conversationId) => request(`/conversations/${encodeURIComponent(conversationId)}/messages?limit=200`)
export const saveResearchNote = (projectId, content, paperId = null) => request(`/projects/${encodeURIComponent(projectId)}/notes`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Research note', content, paper_id: paperId }),
})
export const cancelResearchExecution = (conversationId, executionId) => request(`/conversations/${encodeURIComponent(conversationId)}/executions/${encodeURIComponent(executionId)}/cancel`, { method: 'POST' })

export async function streamResearchChat(conversationId, body, onEvent, signal) {
  const response = await authFetch(`${API_BASE_URL}/api/v1/research/conversations/${encodeURIComponent(conversationId)}/chat`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body), signal,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(error.detail || `Chat request failed (${response.status}).`)
  }
  if (!response.body) throw new Error('Streaming is not supported by this browser.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const parser = createSSEParser(onEvent)
  while (true) {
    const { value, done } = await reader.read()
    parser.push(decoder.decode(value || new Uint8Array(), { stream: !done }), done)
    if (done) break
  }
}
