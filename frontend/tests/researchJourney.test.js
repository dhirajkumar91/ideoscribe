import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { createServer } from 'vite'

import {
  JOURNEY_STEPS,
  gapActionPlan,
  gapStatusLabel,
  gettingStartedChecklist,
  suggestNextSteps,
} from '../src/utils/researchJourney.js'

const ALL_ACTIONS = ['work_on_gap', 'verify', 'edit', 'split', 'create_related', 'discard', 'finalize']
const newGap = { id: 'g1', title: 'Lexical shortcut gap', status: 'active', verification_status: 'unverified', allowed_actions: ALL_ACTIONS }
const checkedGap = { ...newGap, status: 'investigating', verification_status: 'supported' }
const readyGap = {
  id: 'g2', title: 'Confirmed gap', status: 'verified', development_eligible: true, approved_snapshot_id: 'snap-1',
  allowed_actions: ['reopen', 'create_related', 'proceed_to_development'],
}
const lockedButMissing = { ...readyGap, id: 'g3', development_eligible: false, approved_snapshot_id: null }

test('journey lists the five project steps in order', () => {
  assert.deepEqual(JOURNEY_STEPS.map((step) => step.key), ['workspace', 'development', 'manuscripts'])
  assert.equal(gapStatusLabel('verified'), 'Confirmed')
  assert.equal(gapStatusLabel(undefined), 'New')
})

test('each gap gets one recommended action and keeps every other action under More', () => {
  const fresh = gapActionPlan(newGap)
  assert.equal(fresh.primary.action, 'work_on_gap')
  assert.deepEqual(fresh.more.map((item) => item.action), ['verify', 'finalize', 'edit', 'split', 'create_related', 'discard'])

  // In the gap's own chat, the next step is checking it, then confirming it.
  assert.equal(gapActionPlan(newGap, { inChat: true }).primary.action, 'verify')
  assert.equal(gapActionPlan(checkedGap, { inChat: true }).primary.action, 'finalize')

  const ready = gapActionPlan(readyGap)
  assert.equal(ready.primary.label, 'Start building on this gap')
  assert.deepEqual(ready.more.map((item) => item.action), ['write_paper', 'create_related', 'reopen'])

  const missing = gapActionPlan(lockedButMissing)
  assert.equal(missing.primary.action, 'finalize')
  assert.equal(missing.primary.label, 'Finish confirming')

  const discarded = gapActionPlan({ id: 'g4', status: 'discarded', is_discarded: true, allowed_actions: ['restore'] })
  assert.equal(discarded.primary.action, 'restore')
  assert.deepEqual(discarded.more, [])

  // Report-only gaps (no id) cannot be acted on.
  assert.deepEqual(gapActionPlan({ gap_id: 'GAP-1' }), { primary: null, more: [] })
})

test('next-step suggestions follow the research journey', () => {
  assert.deepEqual(suggestNextSteps({ scope: 'general', paperCount: 3 }), [])
  assert.equal(suggestNextSteps({ paperCount: 0 })[0].type, 'upload')

  const noGaps = suggestNextSteps({ paperCount: 2, gaps: [] })
  assert.deepEqual(noGaps.map((step) => step.type), ['find_gaps', 'prompt', 'compare'])
  assert.equal(noGaps[0].primary, true)
  assert.equal(suggestNextSteps({ paperCount: 1, gaps: [] }).some((step) => step.type === 'compare'), false)

  const withGaps = suggestNextSteps({ paperCount: 2, gaps: [newGap] })
  assert.equal(withGaps[0].action, 'work_on_gap')
  assert.match(withGaps[0].label, /Work on: Lexical shortcut gap/)
  assert.equal(withGaps.at(-1).type, 'open_gaps')

  const withReady = suggestNextSteps({ paperCount: 2, gaps: [newGap, readyGap] })
  assert.equal(withReady[0].action, 'develop')

  const exploring = suggestNextSteps({ paperCount: 2, gaps: [newGap], activeGap: newGap })
  assert.deepEqual(exploring.map((step) => step.action || step.type), ['prompt', 'prompt', 'verify', 'finalize'])
  assert.equal(exploring.find((step) => step.primary).action, 'verify')

  const confirmed = suggestNextSteps({ paperCount: 2, gaps: [readyGap], activeGap: readyGap })
  assert.equal(confirmed[0].action, 'develop')
})

test('getting-started checklist ticks off finished steps', () => {
  const none = gettingStartedChecklist({ paperCount: 0, gaps: [] })
  assert.deepEqual(none.map((item) => item.done), [false, false, false])
  const half = gettingStartedChecklist({ paperCount: 2, gaps: [newGap] })
  assert.deepEqual(half.map((item) => item.done), [true, true, false])
  const all = gettingStartedChecklist({ paperCount: 2, gaps: [readyGap] })
  assert.deepEqual(all.map((item) => item.done), [true, true, true])
})

let viteServer
test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
})
test.after(async () => { await viteServer?.close() })

test('journey bar numbers the steps and marks the current one', async () => {
  const ResearchSubNav = (await viteServer.ssrLoadModule('/src/components/ui/ResearchSubNav.jsx')).default
  const html = renderToStaticMarkup(React.createElement(MemoryRouter, null,
    React.createElement(ResearchSubNav, { projectId: 'p1', activeKey: 'development' })))
  for (const label of ['Papers &amp; gaps', 'Plan &amp; build', 'Write paper']) {
    assert.match(html, new RegExp(label))
  }
  // Experiments and results are part of "Plan & build", not steps of their own.
  assert.doesNotMatch(html, /Run experiments|Review results/)
  assert.match(html, /aria-current="step"[^>]*href="\/projects\/p1\/development"/)
  // The legacy "active" prop still highlights the step.
  const legacy = renderToStaticMarkup(React.createElement(MemoryRouter, null,
    React.createElement(ResearchSubNav, { projectId: 'p1', active: 'manuscripts' })))
  assert.match(legacy, /aria-current="step"[^>]*href="\/projects\/p1\/manuscripts"/)
})

test('NextSteps and GapActions render one clear main button', async () => {
  const NextSteps = (await viteServer.ssrLoadModule('/src/components/journey/NextSteps.jsx')).default
  const GapActions = (await viteServer.ssrLoadModule('/src/components/journey/GapActions.jsx')).default
  const steps = suggestNextSteps({ paperCount: 2, gaps: [] })
  const chips = renderToStaticMarkup(React.createElement(NextSteps, { steps, onPick: () => {} }))
  assert.match(chips, /Suggested next steps/)
  assert.match(chips, /Find research gaps in my papers/)
  assert.equal((chips.match(/ws-btn-primary/g) || []).length, 1)

  const actions = renderToStaticMarkup(React.createElement(GapActions, { gap: newGap, onAction: () => {} }))
  assert.match(actions, /Work on this gap/)
  assert.match(actions, /aria-haspopup="menu"/)
  assert.doesNotMatch(actions, /Split into smaller gaps/)
  assert.equal(renderToStaticMarkup(React.createElement(NextSteps, { steps: [], onPick: () => {} })), '')
})
