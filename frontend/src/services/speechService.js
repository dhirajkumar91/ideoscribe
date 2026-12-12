import API_BASE_URL from './api'
import { authFetch } from './http'

let statusPromise = null

/** Whether the server can transcribe voice (checked once per page load). */
export function getSpeechStatus() {
  if (!statusPromise) {
    statusPromise = authFetch(`${API_BASE_URL}/api/speech/status`)
      .then((response) => (response.ok ? response.json() : { transcription: false }))
      .catch(() => ({ transcription: false }))
  }
  return statusPromise
}

/** Upload one recording; resolves to the transcribed text ("" if silent). */
export async function transcribeAudio(blob, { signal } = {}) {
  const type = (blob.type || 'audio/webm').split(';')[0]
  const extension = type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm'
  const form = new FormData()
  form.append('audio', new File([blob], `voice.${extension}`, { type }))

  const response = await authFetch(`${API_BASE_URL}/api/speech/transcribe`, {
    method: 'POST',
    body: form,
    signal,
  })
  if (!response.ok) {
    let message = 'Could not transcribe your voice. Please try again.'
    try {
      const body = await response.json()
      if (body?.detail) message = body.detail
    } catch {
      // keep the generic message
    }
    throw new Error(message)
  }
  const data = await response.json()
  return String(data?.text || '').trim()
}
