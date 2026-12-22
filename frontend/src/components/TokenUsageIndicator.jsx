import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ChartNoAxesColumnIncreasing, RefreshCw } from 'lucide-react'
import {
  USAGE_UPDATED_EVENT,
  fetchTokenUsage,
  formatModelDisplayName,
  formatProviderLabel,
  formatRelativeTime,
  formatTokenCount,
  getCachedTokenUsage,
} from '../services/usageService'

export default function TokenUsageIndicator({
  projectId = null,
  scope = 'general',
  initialOpen = false,
  initialData = null,
}) {
  const effectiveScope = projectId ? 'project' : (scope || 'general')
  const scopeKey = effectiveScope === 'project' ? `project:${projectId}` : `scope:${effectiveScope}`
  const popoverId = useId()
  const containerRef = useRef(null)
  const closeTimerRef = useRef(null)
  const scopeKeyRef = useRef(scopeKey)
  useEffect(() => {
    scopeKeyRef.current = scopeKey
  }, [scopeKey])

  const [open, setOpen] = useState(initialOpen)
  const [pinnedOpen, setPinnedOpen] = useState(initialOpen)
  const [loading, setLoading] = useState(false)
  const [usageState, setUsageState] = useState(() => ({
    scopeKey,
    data: initialData ?? getCachedTokenUsage({ projectId, scope: effectiveScope }),
    error: '',
  }))

  const cachedForScope = getCachedTokenUsage({ projectId, scope: effectiveScope })
  const usage = usageState.scopeKey === scopeKey ? usageState.data : (initialData ?? cachedForScope)
  const error = usageState.scopeKey === scopeKey ? usageState.error : ''

  const loadUsage = useCallback(
    async ({ force = false } = {}) => {
      const targetScopeKey = scopeKey
      if (force || !getCachedTokenUsage({ projectId, scope: effectiveScope })) {
        setLoading(true)
      }
      try {
        const data = await fetchTokenUsage({ projectId, scope: effectiveScope, force })
        if (scopeKeyRef.current !== targetScopeKey) return
        setUsageState({ scopeKey: targetScopeKey, data, error: '' })
      } catch (err) {
        if (scopeKeyRef.current !== targetScopeKey) return
        setUsageState((prev) => ({
          scopeKey: targetScopeKey,
          data: prev.scopeKey === targetScopeKey ? prev.data : null,
          error: err?.message || 'Could not load token usage.',
        }))
      } finally {
        if (scopeKeyRef.current === targetScopeKey) {
          setLoading(false)
        }
      }
    },
    [projectId, effectiveScope, scopeKey],
  )

  // Refresh if already open and user switched project/scope with no fresh cache.
  useEffect(() => {
    if (!open || getCachedTokenUsage({ projectId, scope: effectiveScope })) return undefined
    let active = true
    fetchTokenUsage({ projectId, scope: effectiveScope })
      .then((data) => {
        if (active && scopeKeyRef.current === scopeKey) {
          setUsageState({ scopeKey, data, error: '' })
        }
      })
      .catch((err) => {
        if (active && scopeKeyRef.current === scopeKey) {
          setUsageState({ scopeKey, data: null, error: err?.message || 'Could not load token usage.' })
        }
      })
    return () => {
      active = false
    }
  }, [open, projectId, effectiveScope, scopeKey])

  // Refresh after completed agent turns without polling.
  useEffect(() => {
    const onUsageUpdated = (event) => {
      const updatedProjectId = event?.detail?.projectId || null
      if (projectId && updatedProjectId && String(updatedProjectId) !== String(projectId)) return
      if (open || usage !== null) {
        void loadUsage({ force: true })
      }
    }
    window.addEventListener(USAGE_UPDATED_EVENT, onUsageUpdated)
    return () => window.removeEventListener(USAGE_UPDATED_EVENT, onUsageUpdated)
  }, [projectId, open, usage, loadUsage])

  // Close on Escape or click/tap outside.
  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        setPinnedOpen(false)
        setOpen(false)
      }
    }
    const onPointerDown = (event) => {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setPinnedOpen(false)
        setOpen(false)
      }
    }
    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('pointerdown', onPointerDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('pointerdown', onPointerDown)
    }
  }, [open])

  useEffect(() => {
    return () => {
      if (closeTimerRef.current) window.clearTimeout(closeTimerRef.current)
    }
  }, [])

  const clearCloseTimer = () => {
    if (closeTimerRef.current) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const handleMouseEnter = () => {
    clearCloseTimer()
    setOpen(true)
    if (!getCachedTokenUsage({ projectId, scope: effectiveScope })) {
      void loadUsage()
    }
  }

  const handleMouseLeave = () => {
    if (pinnedOpen) return
    clearCloseTimer()
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false)
    }, 130)
  }

  const handleClick = () => {
    clearCloseTimer()
    if (pinnedOpen && open) {
      setPinnedOpen(false)
      setOpen(false)
    } else {
      setPinnedOpen(true)
      setOpen(true)
      if (!getCachedTokenUsage({ projectId, scope: effectiveScope })) {
        void loadUsage()
      }
    }
  }

  const models = Array.isArray(usage?.models) ? usage.models : []
  const hasUsage = models.length > 0
  const showTriggerCount = hasUsage && usage?.total_tokens !== null && usage?.total_tokens !== undefined && usage.total_tokens > 0
  const scopeLabel = (usage?.scope || effectiveScope) === 'project' ? 'Project' : 'General'
  const updatedText = formatRelativeTime(usage?.updated_at)

  return (
    <div
      ref={containerRef}
      className="relative inline-flex items-center"
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      <button
        type="button"
        onClick={handleClick}
        aria-expanded={open}
        aria-controls={popoverId}
        aria-label="Token usage"
        title="Token usage"
        data-testid="token-usage-trigger"
        className={`inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:border-indigo-200 hover:bg-indigo-50 hover:text-indigo-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 ${
          showTriggerCount ? 'px-2.5' : 'w-9'
        }`}
      >
        <ChartNoAxesColumnIncreasing size={16} aria-hidden="true" />
        {showTriggerCount && (
          <span className="hidden text-xs font-medium tabular-nums sm:inline">
            {formatTokenCount(usage.total_tokens)}
          </span>
        )}
      </button>

      {open && (
        <div
          id={popoverId}
          role="dialog"
          aria-label="Token usage summary"
          data-testid="token-usage-popover"
          className="absolute right-0 top-full z-50 mt-2 w-72 rounded-xl border border-slate-200 bg-white p-3.5 text-slate-900 shadow-xl sm:w-80"
        >
          <div className="flex items-start justify-between gap-2 border-b border-slate-200 pb-2.5">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="text-xs font-semibold tracking-tight text-slate-900">
                  Token Usage
                </span>
                <span className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                  {scopeLabel}
                </span>
              </div>
              {updatedText && (
                <p className="mt-0.5 text-[11px] text-slate-400">{updatedText}</p>
              )}
            </div>
            <button
              type="button"
              onClick={() => void loadUsage({ force: true })}
              disabled={loading}
              aria-label="Refresh token usage"
              title="Refresh token usage"
              className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
            >
              <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
            </button>
          </div>

          <div className="pt-2.5">
            {loading && !usage ? (
              <div className="space-y-2 py-1" data-testid="token-usage-loading">
                <div className="h-10 animate-pulse rounded-lg bg-slate-100" />
                <div className="h-8 animate-pulse rounded-lg bg-slate-100" />
                <div className="h-8 animate-pulse rounded-lg bg-slate-100" />
              </div>
            ) : error ? (
              <div className="space-y-2 py-1 text-xs" data-testid="token-usage-error">
                <p className="text-red-600 dark:text-red-400">{error}</p>
                <button
                  type="button"
                  onClick={() => void loadUsage({ force: true })}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-100"
                >
                  <RefreshCw size={11} /> Retry
                </button>
              </div>
            ) : !hasUsage ? (
              <p className="py-3 text-center text-xs text-slate-500" data-testid="token-usage-empty">
                No token usage yet.
              </p>
            ) : (
              <div className="space-y-2.5">
                <div className="grid grid-cols-3 gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px] tabular-nums">
                  <div>
                    <div className="text-[10px] text-slate-500">Input</div>
                    <div className="font-semibold text-slate-900">
                      {formatTokenCount(usage.input_tokens)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">Output</div>
                    <div className="font-semibold text-slate-900">
                      {formatTokenCount(usage.output_tokens)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">Total</div>
                    <div className="font-semibold text-slate-900">
                      {formatTokenCount(usage.total_tokens)}
                    </div>
                  </div>
                </div>

                {usage.usage_complete === false && (
                  <p className="text-[11px] text-amber-700" data-testid="token-usage-partial-note">
                    Some requests did not report token usage.
                  </p>
                )}

                <div className="max-h-56 divide-y divide-slate-200 overflow-y-auto pr-0.5">
                  {models.map((item) => {
                    const modelTitle = formatModelDisplayName(item.provider, item.model, item.display_name)
                    const provLabel = formatProviderLabel(item.provider, item.provider_label)
                    const reqCount = Number(item.requests || 0)
                    const failedCount = Number(item.failed_requests || 0)

                    return (
                      <div
                        key={`${item.provider}:${item.model}`}
                        className="py-2 first:pt-0.5 last:pb-0.5"
                      >
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="truncate text-xs font-medium text-slate-900" title={item.model}>
                            {modelTitle}
                          </span>
                          <span className="shrink-0 text-[10px] tabular-nums text-slate-400">
                            {reqCount} {reqCount === 1 ? 'req' : 'reqs'}
                            {failedCount > 0 ? ` · ${failedCount} failed` : ''}
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px]">
                          <span className="truncate text-slate-500">{provLabel}</span>
                          {item.usage_available ? (
                            <span className="shrink-0 tabular-nums text-slate-700">
                              Input: {formatTokenCount(item.input_tokens)} | Output: {formatTokenCount(item.output_tokens)}
                              {item.usage_partial ? ' (partial)' : ''}
                            </span>
                          ) : (
                            <span className="shrink-0 text-amber-700">
                              Usage unavailable
                            </span>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
