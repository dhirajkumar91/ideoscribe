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
let ProjectViews
let ProjectViewTabs
let WorkspaceMessageContent

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  const projectViewsModule = await viteServer.ssrLoadModule('/src/components/project/ProjectViews.jsx')
  ProjectViews = projectViewsModule.default
  ProjectViewTabs = projectViewsModule.ProjectViewTabs
  WorkspaceMessageContent = (await viteServer.ssrLoadModule('/src/components/WorkspaceMessageContent.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

// The old right-panel tab names map onto the project views now shown in the centre.
const VIEW_FOR_TAB = { documents: 'papers', analysis: 'summaries', gaps: 'gaps' }

function renderRightPanel(overrides = {}) {
  const scope = overrides.scope || 'project'
  const { activeTab = 'documents', ...rest } = overrides
  const selectedPaperIds = overrides.selectedPaperIds ?? ['paper-1']
  const papers = filterPapersForScope(samplePapers, scope, selectedPaperIds)
  const gaps = filterGapsForScope(sampleGaps, scope, papers)
  return renderToStaticMarkup(
    React.createElement(ProjectViews, {
      scope,
      view: VIEW_FOR_TAB[activeTab] || activeTab,
      setView: () => {},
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
      ...rest,
    }),
  )
}

test('project views sit in the centre with Chat, Papers, Gaps and Summaries tabs in every scope', () => {
  const tabs = renderToStaticMarkup(React.createElement(ProjectViewTabs, { view: 'gaps', setView: () => {}, paperCount: 2, gapCount: 3 }))
  assert.match(tabs, /data-testid="project-view-tabs"/)
  for (const label of ['Chat', 'Papers', 'Gaps', 'Summaries']) assert.match(tabs, new RegExp(`</svg>${label}<`))
  assert.match(tabs, /aria-current="page"[^>]*>(?:(?!<\/button>).)*Gaps/)
  for (const scope of ['general', 'project', 'selected']) {
    const html = renderRightPanel({ scope })
    assert.match(html, /data-testid="project-view"/)
    assert.match(html, new RegExp(`data-scope="${scope}"`))
  }
})

test('General scope displays empty states in Documents, Analysis, and Gaps without leaking project data', () => {
  const docsHtml = renderRightPanel({ scope: 'general', activeTab: 'documents' })
  assert.match(docsHtml, /No papers in a general chat/)
  assert.doesNotMatch(docsHtml, /alpha-transformer\.pdf/)
  assert.doesNotMatch(docsHtml, /beta-retrieval\.pdf/)

  const analysisHtml = renderRightPanel({ scope: 'general', activeTab: 'analysis' })
  assert.match(analysisHtml, /No summaries in a general chat/)
  assert.doesNotMatch(analysisHtml, /Alpha analysis summary/)

  const gapsHtml = renderRightPanel({ scope: 'general', activeTab: 'gaps' })
  assert.match(gapsHtml, /Gaps come from your papers/)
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

test('Papers and Gaps views list every item, with gaps beside their details', () => {
  const manyPapers = Array.from({ length: 10 }, (_, idx) => ({
    id: `paper-${idx + 1}`,
    serverPaperId: `srv-${idx + 1}`,
    file: { name: `very-long-research-paper-filename-number-${idx + 1}.pdf`, size: 512 * 1024 },
    uploadStatus: 'ready',
    analysis: { executive_summary: `Summary ${idx + 1}` },
  }))
  const manyGaps = Array.from({ length: 8 }, (_, idx) => ({
    gap_id: `GAP-${idx + 1}`,
    gap_title: `Expanded Gap Title ${idx + 1}`,
    gap_description: `Detailed description for gap ${idx + 1}.`,
    confidence: idx % 2 === 0 ? 'high' : 'medium',
    supporting_papers: [`very-long-research-paper-filename-number-${idx + 1}.pdf`],
  }))

  const common = {
    scope: 'project',
    papers: manyPapers,
    allProjectPapersCount: manyPapers.length,
    gaps: manyGaps,
    report: { report: { research_gaps: manyGaps } },
    reportKind: 'Research Gaps',
  }
  const papersHtml = renderRightPanel({ ...common, activeTab: 'documents' })
  assert.match(papersHtml, /data-testid="documents-list-container"/)
  assert.match(papersHtml, /very-long-research-paper-filename-number-10\.pdf/)

  const gapsHtml = renderRightPanel({ ...common, activeTab: 'gaps' })
  assert.match(gapsHtml, /data-testid="gap-dashboard-container"/)
  assert.match(gapsHtml, /data-testid="gap-detail-pane"/)
  assert.match(gapsHtml, /Expanded Gap Title 8/)
})

test('Research workspace UI components use semantic neutral-charcoal classes instead of hardcoded navy surfaces', async () => {
  const targets = [
    '../src/components/project/ProjectViews.jsx',
    '../src/components/WorkspaceMessageContent.jsx',
    '../src/components/experiments/CreateExperimentDialog.jsx',
    '../src/components/experiments/ExperimentDashboard.jsx',
    '../src/components/evaluation/EvaluationDashboard.jsx',
    '../src/components/manuscript/ManuscriptDashboard.jsx',
  ]
  for (const rel of targets) {
    const src = await fs.readFile(path.resolve(import.meta.dirname, rel), 'utf8')
    assert.doesNotMatch(src, /bg-\[#0b1020\]|bg-\[#101629\]|bg-\[#0f1527\]|bg-\[#111a2b\]|bg-slate-950/)
    assert.match(src, /ws-/)
  }

  const CreateExperimentDialog = (await viteServer.ssrLoadModule('/src/components/experiments/CreateExperimentDialog.jsx')).default
  const modalHtml = renderToStaticMarkup(
    React.createElement(CreateExperimentDialog, {
      open: true,
      projectId: 'proj-1',
      onClose: () => {},
      onCreated: () => {},
    }),
  )
  assert.match(modalHtml, /ws-modal/)
  assert.match(modalHtml, /Create Controlled Experiment/)
  assert.match(modalHtml, /Training Hyperparameters/)
})

test('Gap Dashboard renders only four canonical lifecycle statuses, updated filters, valid actions, and investigation modals', async () => {
  const persistedGaps = [
    {
      id: 'gap-uuid-0',
      external_gap_key: 'GAP-0',
      title: 'Unexplored clinical recording domain gap',
      description: 'Newly discovered gap ready for investigation.',
      primary_dimension: 'dataset',
      status: 'active',
      verification_status: 'unverified',
      supporting_evidence_count: 0,
      contradicting_evidence_count: 0,
      current_version_number: 1,
      finalized: false,
      is_discarded: false,
      originating_papers: ['paper-a.pdf'],
      allowed_actions: ['work_on_gap', 'view_details', 'verify', 'edit', 'split', 'create_related', 'discard'],
      updated_at: '2026-12-18T00:00:00Z',
    },
    {
      id: 'gap-uuid-1',
      external_gap_key: 'GAP-1',
      title: 'Severity-invariant dysarthric speech encoder',
      description: 'Models fail on unseen severe dysarthria speakers.',
      primary_dimension: 'generalization',
      status: 'investigating',
      verification_status: 'partially_addressed',
      supporting_evidence_count: 2,
      contradicting_evidence_count: 1,
      current_version_number: 2,
      finalized: false,
      is_discarded: false,
      originating_papers: ['paper-a.pdf'],
      investigation_status: 'active',
      allowed_actions: ['work_on_gap', 'view_details', 'verify', 'edit', 'split', 'create_related', 'discard', 'finalize'],
      updated_at: '2026-12-18T00:00:00Z',
    },
    {
      id: 'gap-uuid-2',
      external_gap_key: 'GAP-2',
      title: 'Verified gap ready for hypothesis',
      description: 'Approved snapshot exists.',
      primary_dimension: 'algorithmic',
      status: 'verified',
      verification_status: 'verified_open',
      supporting_evidence_count: 3,
      contradicting_evidence_count: 0,
      current_version_number: 1,
      finalized: true,
      development_eligible: true,
      approved_snapshot_id: 'snap-1',
      approved_snapshot_version: 1,
      finalized_snapshot_id: 'snap-1',
      is_discarded: false,
      originating_papers: ['paper-b.pdf'],
      allowed_actions: ['work_on_gap', 'view_details', 'proceed_to_development', 'reopen', 'edit', 'split', 'create_related', 'discard'],
      updated_at: '2026-12-18T00:00:00Z',
    },
  ]
  const discarded = [
    {
      id: 'gap-uuid-3',
      external_gap_key: 'GAP-3',
      title: 'Discarded obsolete gap',
      description: 'Removed from active consideration.',
      status: 'discarded',
      is_discarded: true,
      allowed_actions: ['view_details', 'restore'],
    },
  ]

  const panelHtml = renderRightPanel({
    scope: 'project',
    activeTab: 'gaps',
    gaps: persistedGaps,
    discardedGaps: discarded,
    activeGapId: 'gap-uuid-1',
    onInvestigateGap: () => {},
    onGapAction: () => {},
  })
  // Each gap shows one recommended action; the rest sit under "More".
  assert.match(panelHtml, /Work on this gap/)
  assert.match(panelHtml, />New</)
  assert.match(panelHtml, />Exploring</)
  assert.match(panelHtml, />Confirmed</)
  assert.match(panelHtml, /Discarded \(1\)/)
  assert.match(panelHtml, /Start building on this gap/)
  assert.match(panelHtml, /aria-haspopup="menu"/)
  assert.doesNotMatch(panelHtml, /Reopen investigation|Proceed to Research Development/)
  assert.doesNotMatch(panelHtml, /Finalized/)
  assert.doesNotMatch(panelHtml, /Identified/)
  assert.doesNotMatch(panelHtml, /Deferred/)
  assert.doesNotMatch(panelHtml, /Rejected/)
  assert.doesNotMatch(panelHtml, /Archive/)
  assert.doesNotMatch(panelHtml, />Defer</)
  assert.doesNotMatch(panelHtml, />Reject</)
  assert.doesNotMatch(panelHtml, /Discarded obsolete gap/)

  const { GapVerifyModal, GapEditModal, GapDecisionModal, GapFinalizeModal, GapSplitModal } = await viteServer.ssrLoadModule('/src/components/GapInvestigationModals.jsx')
  const verifyHtml = renderToStaticMarkup(React.createElement(GapVerifyModal, { gap: persistedGaps[1], busy: false, onRun: () => {}, onClose: () => {} }))
  assert.match(verifyHtml, /Check if this gap is still open/)
  assert.match(verifyHtml, /AI review only/)
  assert.match(verifyHtml, /Web search only/)
  assert.match(verifyHtml, /AI review \+ web search \(recommended\)/)

  const editHtml = renderToStaticMarkup(React.createElement(GapEditModal, { gap: persistedGaps[1], busy: false, onProposeLLM: () => {}, onConfirmEdit: () => {}, onClose: () => {} }))
  assert.match(editHtml, /Before \(v2\)/)
  assert.match(editHtml, /Approve &amp; Save v3/)

  const splitHtml = renderToStaticMarkup(React.createElement(GapSplitModal, { gap: persistedGaps[1], busy: false, onProposeSplit: () => {}, onApproveSplit: () => {}, onClose: () => {} }))
  assert.match(splitHtml, /active/)

  const discardHtml = renderToStaticMarkup(React.createElement(GapDecisionModal, { mode: 'discard', gap: persistedGaps[1], busy: false, onConfirm: () => {}, onClose: () => {} }))
  assert.match(discardHtml, /Confirm discard/)
  assert.doesNotMatch(discardHtml, /Defer|Reject/)

  const approveHtml = renderToStaticMarkup(React.createElement(GapFinalizeModal, { gap: persistedGaps[1], detail: persistedGaps[1], busy: false, onFinalize: () => {}, onClose: () => {} }))
  assert.match(approveHtml, /Confirm this gap/)
  assert.doesNotMatch(approveHtml, /[Ii]mmutable/)

  const unlinkedVerifiedHtml = renderRightPanel({
    scope: 'project',
    activeTab: 'gaps',
    gaps: [{
      ...persistedGaps[1],
      id: 'gap-uuid-legacy-verified',
      external_gap_key: 'GAP-LEGACY-VER',
      status: 'verified',
      verification_status: 'verified',
      finalized: false,
      development_eligible: false,
      approved_snapshot_id: null,
      approved_snapshot_version: null,
      finalized_snapshot_id: null,
      development_eligibility_reason: 'Verified research gap is missing an approved immutable snapshot.',
      allowed_actions: ['work_on_gap', 'view_details', 'complete_snapshot_approval', 'finalize', 'reopen', 'edit', 'split', 'create_related', 'discard'],
    }],
    discardedGaps: [],
    onInvestigateGap: () => {},
    onGapAction: () => {},
  })
  assert.doesNotMatch(unlinkedVerifiedHtml, /Start building on this gap/)
  assert.match(unlinkedVerifiedHtml, /Finish confirming this gap before you build on it/)
  assert.match(unlinkedVerifiedHtml, /Finish confirming/)

  const unlinkedDashboardHtml = renderRightPanel({
    scope: 'project',
    activeTab: 'gaps',
    gaps: [{
      ...persistedGaps[1],
      id: 'gap-uuid-legacy-verified',
      external_gap_key: 'GAP-LEGACY-VER',
      status: 'verified',
      verification_status: 'verified',
      finalized: false,
      development_eligible: false,
      approved_snapshot_id: null,
      approved_snapshot_version: null,
      finalized_snapshot_id: null,
      development_eligibility_reason: 'Verified research gap is missing an approved immutable snapshot.',
      allowed_actions: ['work_on_gap', 'view_details', 'complete_snapshot_approval', 'finalize', 'reopen', 'edit', 'split', 'create_related', 'discard'],
    }],
    discardedGaps: [],
    onInvestigateGap: () => {},
    onGapAction: () => {},
  })
  assert.doesNotMatch(unlinkedDashboardHtml, /Start building on this gap/)
  assert.match(unlinkedDashboardHtml, /Not fully confirmed yet/)
  assert.match(unlinkedDashboardHtml, /Finish confirming/)
})
