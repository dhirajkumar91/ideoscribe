import API_BASE_URL from "./api"
import { authFetch } from './http'

export async function getTableDetails(tableId) {
  if (!tableId) {
    throw new Error('A valid table ID is required.')
  }

  const response = await authFetch(
    `${API_BASE_URL}/api/tables/${encodeURIComponent(tableId)}`
  )

  let data = {}

  try {
    data = await response.json()
  } catch {
    // Keep a useful fallback error if the server did not return JSON.
  }

  if (!response.ok) {
    throw new Error(data.detail || 'Unable to load table extraction details.')
  }

  return data
}
