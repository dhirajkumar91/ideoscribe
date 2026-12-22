
import API_BASE_URL from "./api"
import { authFetch } from './http'

// Fetch one page of registered documents (newest first).
// `search` matches across the whole library on the server; `status` filters
// by processing status. The response also carries `total`, per-status
// `status_counts` for the search, and whole-library totals in `library`.
export async function getDocuments({ limit = 25, offset = 0, search = '', status = '' } = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (search && search.trim()) params.set('search', search.trim())
  if (status && status !== 'all') params.set('status', status)

  const response = await authFetch(`${API_BASE_URL}/api/documents/?${params}`)

  if (!response.ok) {
    throw new Error(`Failed to fetch documents: ${response.status}`)
  }

  return response.json()
}

// Start processing or retry a single document.
export async function startSingleProcessing(documentId) {
  const response = await authFetch(
    `${API_BASE_URL}/api/processing/${documentId}`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
    }
  )

  const data = await response.json()

  if (!response.ok) {
    throw new Error(data.detail || 'Failed to start document processing.')
  }

  return data
}

// Start batch processing: the given pending documents (`documentIds`), or the
// `limit` oldest pending ones.
export async function startBatchProcessing({ limit, documentIds }) {
  const response = await authFetch(
    `${API_BASE_URL}/api/processing/batch`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(documentIds ? { document_ids: documentIds } : { limit }),
    }
  )

  const data = await response.json()

  if (!response.ok) {
    throw new Error(data.detail || 'Failed to start batch processing.')
  }

  return data
}

// Get current processing job status.
export async function getProcessingStatus() {
  const response = await authFetch(
    `${API_BASE_URL}/api/processing/status`
  )

  if (!response.ok) {
    throw new Error(`Failed to fetch processing status: ${response.status}`)
  }

  return response.json()
}
