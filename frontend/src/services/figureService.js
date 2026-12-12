import API_BASE_URL from "./api"

// Search results carry image_url relative to the API ("/api/figures/<id>/image").
export function figureImageUrl(figure) {
  if (!figure?.image_url) return null
  return `${API_BASE_URL}${figure.image_url}`
}

export async function getDocumentFigures(documentId) {
  const response = await fetch(
    `${API_BASE_URL}/api/figures/document/${encodeURIComponent(documentId)}`
  )
  if (!response.ok) {
    throw new Error('Unable to load figures for this document.')
  }
  return response.json()
}
