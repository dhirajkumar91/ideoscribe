import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

import {
  assessGapsForScope,
  buildGeneralConversationPayload,
  cancelExecutionServerFirst,
  filterGapsForScope,
  filterPapersForScope,
  normalizeWebSources,
  parseMessageSegments,
  restoreConversationWebSearch,
} from '../src/utils/projectConversation.js'

const samplePapers = [
  {
    id: 'paper-1',
    serverPaperId: '123e4567-e89b-42d3-a456-426614174000',
    file: { name: 'alpha-transformer.pdf', size: 1024 * 1024 },
    uploadStatus: 'ready',
    analysis: { executive_summary: 'Alpha analysis summary' },
  },
  {
    id: 'paper-2',
    serverPaperId: '123e4567-e89b-42d3-a456-426614174001',
    file: { name: 'beta-retrieval.pdf', size: 2048 * 1024 },
    uploadStatus: 'ready',
    analysis: { executive_summary: 'Beta analysis summary' },
  },
]

const sampleGaps = [
  {
    gap_id: 'GAP-1',
    gap_title: 'Alpha scalability gap',
    gap_description: 'Alpha lacks long-context evaluation.',
    confidence: 'high',
    supporting_papers: ['alpha-transformer.pdf'],
  },
  {
    gap_id: 'GAP-2',
    gap_title: 'Beta benchmark gap',
    gap_description: 'Beta lacks multilingual datasets.',
    confidence: 'medium',
    supporting_papers: ['beta-retrieval.pdf'],
  },
]

let viteServer
let WorkspaceRightPanel
let WorkspaceMessageContent

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  WorkspaceRightPanel = (await viteServer.ssrLoadModule('/src/components/WorkspaceRightPanel.jsx')).default
  WorkspaceMessageContent = (await viteServer.ssrLoadModule('/src/components/WorkspaceMessageContent.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

function renderRightPanel(overrides = {}) {
  const scope = overrides.scope || 'project'
  const selectedPaperIds = overrides.selectedPaperIds ?? ['paper-1']
  const papers = filterPapersForScope(samplePapers, scope, selectedPaperIds)
  const gaps = filterGapsForScope(sampleGaps, scope, papers)
  return renderToStaticMarkup(
    React.createElement(WorkspaceRightPanel, {
      scope,
      activeTab: 'documents',
      setActiveTab: () => {},
      mobilePanelOpen: false,
      setMobilePanelOpen: () => {},
      papers,
      allProjectPapersCount: samplePapers.length,
      selectedPaperId: papers[0]?.id || null,
      setSelectedPaperId: () => {},
      selectedPaperIds,
      togglePaperSelection: () => {},
      analyzingPaperIds: [],
      analyzePaper: () => {},
      uploadPaper: () => {},
      removePaper: () => {},
      onAddPapersClick: () => {},
      gaps,
      selectedGapIndex: 0,
      setSelectedGapIndex: () => {},
      report: scope === 'general' ? null : { report: { research_gaps: gaps } },
      reportKind: scope === 'general' ? '' : 'Research Gaps',
      loading: false,
      runAction: () => {},
      onSwitchToProjectScope: () => {},
      ...overrides,
    }),
  )
}

test('keeps the right panel visible in General, Project, and Selected Papers scopes', () => {
  for (const scope of ['general', 'project', 'selected']) {
    const html = renderRightPanel({ scope })
    assert.match(html, /data-testid="workspace-right-panel"/)
    assert.match(html, new RegExp(`data-scope="${scope}"`))
    assert.match(html, />Documents</)
    assert.match(html, />Analysis</)
    assert.match(html, />Gaps</)
  }
})

test('General scope displays empty states in Documents, Analysis, and Gaps without leaking project data', () => {
  const docsHtml = renderRightPanel({ scope: 'general', activeTab: 'documents' })
  assert.match(docsHtml, /No project documents attached/)
  assert.doesNotMatch(docsHtml, /alpha-transformer\.pdf/)
  assert.doesNotMatch(docsHtml, /beta-retrieval\.pdf/)

  const analysisHtml = renderRightPanel({ scope: 'general', activeTab: 'analysis' })
  assert.match(analysisHtml, /Paper analysis unavailable in General scope/)
  assert.doesNotMatch(analysisHtml, /Alpha analysis summary/)

  const gapsHtml = renderRightPanel({ scope: 'general', activeTab: 'gaps' })
  assert.match(gapsHtml, /Research gaps require project documents/)
  assert.doesNotMatch(gapsHtml, /Alpha scalability gap/)
})

test('Project scope preserves existing documents, reports, and gaps; Selected Papers scope isolates selected items', () => {
  const projectDocs = renderRightPanel({ scope: 'project', activeTab: 'documents' })
  assert.match(projectDocs, /alpha-transformer\.pdf/)
  assert.match(projectDocs, /beta-retrieval\.pdf/)

  const projectAnalysis = renderRightPanel({ scope: 'project', activeTab: 'analysis' })
  assert.match(projectAnalysis, /Alpha analysis summary/)

  const selectedDocs = renderRightPanel({ scope: 'selected', activeTab: 'documents', selectedPaperIds: ['paper-1'] })
  assert.match(selectedDocs, /alpha-transformer\.pdf/)
  assert.doesNotMatch(selectedDocs, /beta-retrieval\.pdf/)

  const selectedGaps = renderRightPanel({ scope: 'selected', activeTab: 'gaps', selectedPaperIds: ['paper-1'] })
  assert.match(selectedGaps, /Alpha scalability gap/)
  assert.doesNotMatch(selectedGaps, /Beta benchmark gap/)
})

test('Sidebar no longer displays a separate General AI Assistant item and workspace has no extra header strip', async () => {
  const layoutSource = await fs.readFile(path.resolve(import.meta.dirname, '../src/layouts/UserLayout.jsx'), 'utf8')
  assert.doesNotMatch(layoutSource, /General AI Assistant/)
  assert.match(layoutSource, /!isWorkspacePage && \(\s*<header/)
})

test('General conversations remain accessible in the unified workspace and restore Web Search state', async () => {
  assert.deepEqual(buildGeneralConversationPayload('General', { webSearchEnabled: true }), {
    title: 'General',
    scope: 'general',
    selected_paper_ids: [],
    web_search_enabled: true,
  })
  assert.equal(restoreConversationWebSearch({ web_search_enabled: true }), true)
  assert.equal(restoreConversationWebSearch({ web_search_enabled: false }), false)
  assert.equal(restoreConversationWebSearch(null), false)

  const appSource = await fs.readFile(path.resolve(import.meta.dirname, '../src/App.jsx'), 'utf8')
  assert.match(appSource, /path="\/assistant\/:conversationId\?"/)
  assert.match(appSource, /path="\/projects\/:projectId"/)
})

test('Search citations render as safe clickable links', () => {
  const segments = parseMessageSegments('See [Attention](https://arxiv.org/abs/1706.03762) and https://pytorch.org/docs/.')
  assert.equal(segments.filter((s) => s.type === 'link').length, 2)
  assert.equal(normalizeWebSources([{ title: 'Bad', url: 'javascript:alert(1)' }]).length, 0)

  const html = renderToStaticMarkup(
    React.createElement(WorkspaceMessageContent, {
      content: 'Transformers use self-attention [1] via [Attention Paper](https://arxiv.org/abs/1706.03762).',
      sources: [
        {
          index: 1,
          title: 'Attention Is All You Need',
          url: 'https://arxiv.org/abs/1706.03762',
          domain: 'arxiv.org',
          snippet: 'We propose a new simple network architecture, the Transformer.',
        },
      ],
    }),
  )
  assert.match(html, /href="https:\/\/arxiv\.org\/abs\/1706\.03762"/)
  assert.match(html, /target="_blank"/)
  assert.match(html, /rel="noopener noreferrer"/)
  assert.match(html, /Attention Is All You Need/)
  assert.match(html, /arxiv\.org/)
})

test('Selected Papers gap isolation rejects missing attribution, similar filenames, and unrelated gaps', () => {
  const papers = [
    { id: 'p-1', serverPaperId: 'srv-1', analysisId: 'ana-1', file: { name: 'paper.pdf', size: 100 } },
    { id: 'p-2', serverPaperId: 'srv-2', analysisId: 'ana-2', file: { name: 'paper-v2.pdf', size: 100 } },
    { id: 'p-3', serverPaperId: 'srv-3', analysisId: 'ana-3', file: { name: 'other.pdf', size: 100 } },
  ]

  // 1. Missing attribution never exposes unfiltered gaps
  const unattributed = [{ gap_id: 'G1', gap_title: 'Unattributed gap', gap_description: 'Missing attribution' }]
  const missingResult = assessGapsForScope(unattributed, 'selected', [papers[0]])
  assert.equal(missingResult.gaps.length, 0)
  assert.equal(missingResult.attributionMissing, true)

  const panelMissingHtml = renderRightPanel({
    scope: 'selected',
    activeTab: 'gaps',
    papers: [papers[0]],
    gaps: [],
    gapAttributionMissing: true,
  })
  assert.match(panelMissingHtml, /No gaps attributed to selected papers/)

  // 2. Similar filenames ("paper.pdf" vs "paper-v2.pdf") do not leak via substring matching
  const similarGaps = [
    { gap_id: 'G1', gap_title: 'Exact paper gap', supporting_papers: ['paper.pdf'] },
    { gap_id: 'G2', gap_title: 'V2 paper gap', supporting_papers: ['paper-v2.pdf'] },
    { gap_id: 'G3', gap_title: 'Cross leak gap', supporting_papers: ['paper.pdf', 'other.pdf'] },
  ]
  const onlyPaper1 = filterGapsForScope(similarGaps, 'selected', [papers[0]])
  assert.deepEqual(onlyPaper1.map((g) => g.gap_id), ['G1'])

  // 3. Multiple selected papers & stable paper IDs
  const idAttributed = [
    { gap_id: 'ID-1', supporting_paper_ids: ['srv-1'] },
    { gap_id: 'ID-2', supporting_paper_ids: ['srv-1', 'srv-2'] },
    { gap_id: 'ID-3', supporting_paper_ids: ['srv-3'] },
  ]
  const multiSelected = filterGapsForScope(idAttributed, 'selected', [papers[0], papers[1]])
  assert.deepEqual(multiSelected.map((g) => g.gap_id), ['ID-1', 'ID-2'])
})

test('cancelExecutionServerFirst calls server cancel before aborting stream and handles completed executions', async () => {
  const order = []
  const status = await cancelExecutionServerFirst({
    conversationId: 'conv-1',
    executionId: 'exec-1',
    cancelExecution: async (c, e) => {
      order.push(`server:${c}:${e}`)
      return { status: 'cancellation_requested' }
    },
    abortController: {
      abort: () => order.push('abort'),
    },
  })
  assert.equal(status, 'cancellation_requested')
  assert.deepEqual(order, ['server:conv-1:exec-1', 'abort'])

  const completedStatus = await cancelExecutionServerFirst({
    conversationId: 'conv-1',
    executionId: 'exec-1',
    cancelExecution: async () => ({ status: 'completed' }),
    abortController: { abort: () => order.push('abort-2') },
  })
  assert.equal(completedStatus, 'completed')
})
