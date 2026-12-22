import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let viteServer
let TokenUsageIndicator
let clearAllUsageCache
let fetchTokenUsage
let formatModelDisplayName
let formatTokenCount

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  const usageSvc = await viteServer.ssrLoadModule('/src/services/usageService.js')
  clearAllUsageCache = usageSvc.clearAllUsageCache
  fetchTokenUsage = usageSvc.fetchTokenUsage
  formatModelDisplayName = usageSvc.formatModelDisplayName
  formatTokenCount = usageSvc.formatTokenCount
  TokenUsageIndicator = (await viteServer.ssrLoadModule('/src/components/TokenUsageIndicator.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

test('formatTokenCount and formatModelDisplayName format counts and unavailable values honestly', () => {
  assert.equal(formatTokenCount(0), '0')
  assert.equal(formatTokenCount(540), '540')
  assert.equal(formatTokenCount(5200), '5.2K')
  assert.equal(formatTokenCount(12400), '12.4K')
  assert.equal(formatTokenCount(12000), '12K')
  assert.equal(formatTokenCount(1500000), '1.5M')
  assert.equal(formatTokenCount(null), 'Unavailable')
  assert.equal(formatTokenCount(undefined), 'Unavailable')

  assert.equal(formatModelDisplayName('groq', 'qwen/qwen3.8-27b'), 'Qwen 3.8 27B')
  assert.equal(formatModelDisplayName('groq', 'openai/gpt-oss-120b'), 'GPT-OSS 120B')
  assert.equal(formatModelDisplayName('gemini', 'gemini-3.8-flash'), 'Gemini 3.8 Flash')
})

test('fetchTokenUsage caches responses, deduplicates concurrent calls, and passes project/general scope', async () => {
  clearAllUsageCache()
  const originalFetch = globalThis.fetch
  let fetchCalls = 0
  const requestedUrls = []

  globalThis.fetch = async (url) => {
    fetchCalls += 1
    requestedUrls.push(String(url))
    return new Response(
      JSON.stringify({
        scope: String(url).includes('project_id=') ? 'project' : 'general',
        project_id: String(url).includes('project_id=') ? 'proj-1' : null,
        input_tokens: 12400,
        output_tokens: 8700,
        total_tokens: 21100,
        models: [
          {
            provider: 'groq',
            model: 'qwen/qwen3.8-27b',
            input_tokens: 12400,
            output_tokens: 8700,
            total_tokens: 21100,
            requests: 4,
          },
        ],
        usage_complete: true,
      }),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    )
  }

  try {
    // Concurrent calls for the same project deduplicate to 1 network request
    const [a, b] = await Promise.all([
      fetchTokenUsage({ projectId: 'proj-1', scope: 'project' }),
      fetchTokenUsage({ projectId: 'proj-1', scope: 'project' }),
    ])
    assert.equal(fetchCalls, 1)
    assert.equal(a.total_tokens, 21100)
    assert.equal(b.total_tokens, 21100)

    // Subsequent call within TTL uses cache
    await fetchTokenUsage({ projectId: 'proj-1', scope: 'project' })
    assert.equal(fetchCalls, 1)

    // Different scope (general) issues a separate request without project_id
    const gen = await fetchTokenUsage({ projectId: null, scope: 'general' })
    assert.equal(fetchCalls, 2)
    assert.equal(gen.scope, 'general')
    assert.match(requestedUrls[0], /scope=project/)
    assert.match(requestedUrls[0], /project_id=proj-1/)
    assert.doesNotMatch(requestedUrls[1], /project_id=/)
  } finally {
    globalThis.fetch = originalFetch
    clearAllUsageCache()
  }
})

test('TokenUsageIndicator renders trigger, popover states, and sits beside ThemeToggle across layouts', async () => {
  const triggerHtml = renderToStaticMarkup(React.createElement(TokenUsageIndicator, { projectId: 'proj-1', scope: 'project' }))
  assert.match(triggerHtml, /data-testid="token-usage-trigger"/)
  assert.match(triggerHtml, /aria-label="Token usage"/)

  const emptyPopoverHtml = renderToStaticMarkup(
    React.createElement(TokenUsageIndicator, {
      projectId: null,
      scope: 'general',
      initialOpen: true,
      initialData: { scope: 'general', project_id: null, input_tokens: 0, output_tokens: 0, total_tokens: 0, models: [], usage_complete: true },
    }),
  )
  assert.match(emptyPopoverHtml, /data-testid="token-usage-popover"/)
  assert.match(emptyPopoverHtml, />General</)
  assert.match(emptyPopoverHtml, /No token usage yet\./)

  const populatedPopoverHtml = renderToStaticMarkup(
    React.createElement(TokenUsageIndicator, {
      projectId: 'proj-1',
      scope: 'project',
      initialOpen: true,
      initialData: {
        scope: 'project',
        project_id: 'proj-1',
        input_tokens: 12400,
        output_tokens: 8700,
        total_tokens: 21100,
        usage_complete: false,
        models: [
          {
            provider: 'groq',
            model: 'qwen/qwen3.8-27b',
            input_tokens: 5200,
            output_tokens: 3100,
            total_tokens: 8300,
            requests: 4,
            failed_requests: 0,
            usage_available: true,
            usage_partial: false,
          },
          {
            provider: 'gemini',
            model: 'gemini-3.8-flash',
            input_tokens: null,
            output_tokens: null,
            total_tokens: null,
            requests: 1,
            failed_requests: 0,
            usage_available: false,
            usage_partial: false,
          },
        ],
      },
    }),
  )
  assert.match(populatedPopoverHtml, />Project</)
  assert.match(populatedPopoverHtml, />12\.4K</)
  assert.match(populatedPopoverHtml, />8\.7K</)
  assert.match(populatedPopoverHtml, />21\.1K</)
  assert.match(populatedPopoverHtml, /Qwen 3\.8 27B/)
  assert.match(populatedPopoverHtml, /Gemini 3\.8 Flash/)
  assert.match(populatedPopoverHtml, /Usage unavailable/)
  assert.match(populatedPopoverHtml, /Some requests did not report token usage\./)

  const root = path.resolve(import.meta.dirname, '..')
  const headerFiles = [
    'src/layouts/UserLayout.jsx',
    'src/pages/ProjectWorkspace.jsx',
    'src/components/development/GapDevelopmentWorkspace.jsx',
    'src/components/experiments/ExperimentDashboard.jsx',
    'src/components/evaluation/EvaluationDashboard.jsx',
    'src/components/manuscript/ManuscriptDashboard.jsx',
  ]
  for (const rel of headerFiles) {
    const src = await fs.readFile(path.join(root, rel), 'utf8')
    assert.match(src, /<TokenUsageIndicator[\s\S]*?\/>[\s\S]{0,8}\s*<ThemeToggle \/>/, `${rel} must render TokenUsageIndicator beside ThemeToggle`)
  }
})
