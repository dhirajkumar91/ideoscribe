import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { createServer } from 'vite'

let viteServer
let GapFinalizeModal
let GapDevelopmentWorkspace
let gapDevUtils

test.before(async () => {
  if (typeof globalThis.window === 'undefined') {
    globalThis.window = {
      matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
      localStorage: { getItem: () => null, setItem: () => {} },
    }
  }
  if (typeof globalThis.localStorage === 'undefined') {
    globalThis.localStorage = globalThis.window.localStorage
  }
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  GapFinalizeModal = (await viteServer.ssrLoadModule('/src/components/GapInvestigationModals.jsx')).GapFinalizeModal
  GapDevelopmentWorkspace = (await viteServer.ssrLoadModule('/src/components/development/GapDevelopmentWorkspace.jsx')).default
  gapDevUtils = await viteServer.ssrLoadModule('/src/utils/gapDevelopment.js')
})

test.after(async () => {
  await viteServer?.close()
})

test('GapFinalizeModal displays Research Gap Verified and Approved confirmation with Proceed CTA', () => {
  const html = renderToStaticMarkup(
    React.createElement(GapFinalizeModal, {
      gap: { id: 'gap-1', title: 'Dysarthric Speaker Shift', description: 'Gap desc', current_version_number: 2 },
      detail: null,
      busy: false,
      approvedResult: {
        id: 'gap-1',
        status: 'verified',
        current_version_number: 2,
        finalized_snapshot_id: 'snap-1234567890',
        finalized_snapshot: {
          id: 'snap-1234567890',
          content_checksum: '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
        },
      },
      onFinalize: () => {},
      onProceedToDevelopment: () => {},
      onClose: () => {},
    }),
  )
  assert.match(html, /Research Gap Verified and Approved/)
  assert.match(html, /immutable snapshot has been created/i)
  assert.match(html, /Proceed to Research Development/)
  assert.doesNotMatch(html, /Finalized/)
})

test('gapDevelopment helpers compute 7-stage progress and validate snapshot provenance', () => {
  assert.equal(gapDevUtils.DEVELOPMENT_STAGES.length, 7)

  const ws = {
    id: 'ws-1',
    finalized_snapshot_id: 'snap-abc',
    snapshot_digest: 'deadbeef',
    current_stage: 'methodology',
    status: 'active',
    stage_statuses: {
      hypothesis: 'completed',
      solution_design: 'completed',
      methodology: 'in_progress',
      architecture: 'not_started',
      experiment_planning: 'not_started',
      implementation: 'not_started',
      evaluation: 'not_started',
    },
    frozen_snapshot: {
      id: 'snap-abc',
      gap_version_number: 3,
      title: 'Frozen Gap Title',
      description: 'Immutable description',
      approved_by: 'researcher-1',
      originating_papers: ['paper1.pdf'],
      supporting_evidence: ['ev1'],
      contradicting_evidence: [],
      known_limitations: ['Small sample'],
    },
    live_gap_state: {
      is_snapshot_active: true,
      is_reopened_or_superseded: false,
      why_it_matters: 'Critical gap',
    },
    verification_reports: [{ id: 'vr-1', verification_status: 'verified', novelty_verdict: 'novel' }],
  }

  const prog = gapDevUtils.stageProgressSummary(ws)
  assert.equal(prog.completedCount, 2)
  assert.equal(prog.totalCount, 7)
  assert.equal(prog.percent, 29)

  const meta = gapDevUtils.extractSnapshotCardMetadata(ws)
  assert.equal(meta.statusBadge, 'Verified')
  assert.equal(meta.snapshotVersion, 'v3')
  assert.equal(meta.title, 'Frozen Gap Title')

  assert.equal(gapDevUtils.validateProvenanceLinkage({ finalized_snapshot_id: 'snap-abc' }, ws), true)
  assert.equal(gapDevUtils.validateProvenanceLinkage({ finalized_snapshot_id: 'snap-other' }, ws), false)
})

test('GapDevelopmentWorkspace renders initial SSR shell safely', () => {
  const html = renderToStaticMarkup(
    React.createElement(
      MemoryRouter,
      { initialEntries: ['/projects/proj-1/development/ws-1'] },
      React.createElement(
        Routes,
        null,
        React.createElement(Route, {
          path: '/projects/:projectId/development/:workspaceId?',
          element: React.createElement(GapDevelopmentWorkspace),
        }),
      ),
    ),
  )
  assert.match(html, /Verified Gap Development Workspace/)
  assert.match(html, /Loading verified research development workspace/)
})
