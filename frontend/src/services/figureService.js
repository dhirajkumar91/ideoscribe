import API_BASE_URL from "./api"
import { authFetch } from './http'

// Search results carry image_url relative to the API ("/api/figures/<id>/image").
export function figureImageUrl(figure) {
  if (!figure?.image_url) return null
  return `${API_BASE_URL}${figure.image_url}`
}

// Figure images need the session token, which an <img src> cannot send, so
// they are fetched here and shown from object URLs. Cached per URL for the
// page's lifetime so the card and the full-size view share one download.
const imageCache = new Map()

export function loadFigureImage(figure) {
  const url = figureImageUrl(figure)
  if (!url) return Promise.reject(new Error('No image for this figure.'))
  if (!imageCache.has(url)) {
    const pending = authFetch(url)
      .then((response) => {
        if (!response.ok) throw new Error(`Image request failed: ${response.status}`)
        return response.blob()
      })
      .then((blob) => URL.createObjectURL(blob))
      .catch((error) => {
        imageCache.delete(url) // allow a retry later
        throw error
      })
    imageCache.set(url, pending)
  }
  return imageCache.get(url)
}

export async function getDocumentFigures(documentId) {
  const response = await authFetch(
    `${API_BASE_URL}/api/figures/document/${encodeURIComponent(documentId)}`
  )
  if (!response.ok) {
    throw new Error('Unable to load figures for this document.')
  }
  return response.json()
}
