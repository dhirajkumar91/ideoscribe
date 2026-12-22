import API_BASE_URL from './api.js'
import { authFetch } from './http.js'

export const USAGE_UPDATED_EVENT = 'ideoscribe:usage-updated'

const CACHE_TTL_MS = 15_000
const usageCache = new Map()
const inflightRequests = new Map()

function buildScopeKey(projectId, scope) {
  const cleanProj = projectId ? String(projectId).trim() : ''
  const cleanScope = cleanProj ? 'project' : (scope || 'general').toLowerCase()
  return cleanProj ? `project:${cleanProj}` : `scope:${cleanScope}`
}

export function formatTokenCount(value) {
  if (value === null || value === undefined) return 'Unavailable'
  const num = Number(value)
  if (!Number.isFinite(num) || num < 0) return 'Unavailable'
  if (num === 0) return '0'
  if (num < 1000) return String(Math.round(num))
  if (num < 1_000_000) {
    const decimals = num >= 100_000 ? 0 : 1
    return `${(num / 1000).toFixed(decimals).replace(/\.0$/, '')}K`
  }
  return `${(num / 1_000_000).toFixed(2).replace(/\.?0+$/, '')}M`
}

const KNOWN_MODEL_NAMES = {
  'qwen/qwen3.8-27b': 'Qwen 3.8 27B',
  'openai/gpt-oss-120b': 'GPT-OSS 120B',
  'gpt-oss-120b': 'GPT-OSS 120B',
  'gemini-3.8-flash': 'Gemini 3.8 Flash',
  'gemini-3.5-flash-lite': 'Gemini 3.5 Flash Lite',
}

export function formatModelDisplayName(provider, model, explicitDisplayName = null) {
  if (explicitDisplayName) return explicitDisplayName
  const raw = String(model || '').trim()
  if (KNOWN_MODEL_NAMES[raw]) return KNOWN_MODEL_NAMES[raw]
  const tail = raw.split('/').pop().split(':')[0]
  const words = tail
    .replaceAll('-', ' ')
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => (['gpt', 'oss', 'llm', 'ai'].includes(part.toLowerCase()) ? part.toUpperCase() : part.charAt(0).toUpperCase() + part.slice(1)))
  const base = words.join(' ') || raw
  if (String(provider || '').toLowerCase() === 'sambanova' && !base.toLowerCase().includes('sambanova')) {
    return `SambaNova ${base}`
  }
  return base
}

export function formatProviderLabel(provider, explicitLabel = null) {
  if (explicitLabel) return explicitLabel
  const norm = String(provider || '').trim().toLowerCase()
  const labels = {
    groq: 'Groq',
    sambanova: 'SambaNova',
    openrouter: 'OpenRouter',
    gemini: 'Gemini',
  }
  return labels[norm] || (norm ? norm.charAt(0).toUpperCase() + norm.slice(1) : 'Provider')
}

export function formatRelativeTime(isoString) {
  if (!isoString) return ''
  const parsed = Date.parse(isoString)
  if (!Number.isFinite(parsed)) return ''
  const diffSec = Math.max(0, Math.round((Date.now() - parsed) / 1000))
  if (diffSec < 60) return 'Updated just now'
  const diffMin = Math.round(diffSec / 60)
  if (diffMin < 60) return `Updated ${diffMin}m ago`
  const diffHr = Math.round(diffMin / 60)
  if (diffHr < 24) return `Updated ${diffHr}h ago`
  return new Date(parsed).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function getCachedTokenUsage({ projectId = null, scope = 'general' } = {}) {
  const key = buildScopeKey(projectId, scope)
  const entry = usageCache.get(key)
  if (!entry) return null
  if (Date.now() - entry.fetchedAt > CACHE_TTL_MS) return null
  return entry.data
}

export function invalidateTokenUsageCache(projectId = null) {
  if (!projectId) {
    usageCache.clear()
    return
  }
  const cleanProj = String(projectId).trim()
  usageCache.delete(`project:${cleanProj}`)
}

export function notifyTokenUsageUpdated(projectId = null) {
  invalidateTokenUsageCache(projectId)
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    window.dispatchEvent(new CustomEvent(USAGE_UPDATED_EVENT, { detail: { projectId } }))
  }
}

export function clearAllUsageCache() {
  usageCache.clear()
  inflightRequests.clear()
}

export async function fetchTokenUsage({ projectId = null, scope = 'general', force = false } = {}) {
  const cleanProj = projectId ? String(projectId).trim() : ''
  const effectiveScope = cleanProj ? 'project' : (scope || 'general').toLowerCase()
  const key = buildScopeKey(cleanProj, effectiveScope)

  if (!force) {
    const cached = getCachedTokenUsage({ projectId: cleanProj || null, scope: effectiveScope })
    if (cached) return cached
    if (inflightRequests.has(key)) return inflightRequests.get(key)
  }

  const params = new URLSearchParams()
  params.set('scope', effectiveScope)
  if (cleanProj) params.set('project_id', cleanProj)

  const reqPromise = (async () => {
    const response = await authFetch(`${API_BASE_URL}/api/v1/agents/providers/usage?${params.toString()}`)
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) {
      throw new Error(typeof payload.detail === 'string' ? payload.detail : `Unable to load token usage (${response.status}).`)
    }
    usageCache.set(key, { fetchedAt: Date.now(), data: payload })
    return payload
  })().finally(() => {
    inflightRequests.delete(key)
  })

  inflightRequests.set(key, reqPromise)
  return reqPromise
}
