import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

import { stageAccessMap } from '../src/utils/gapDevelopment.js'
import { dashboardGuide, developmentStepGuide } from '../src/utils/stageGuide.js'

function workspace(artifacts = {}, extra = {}) {
  return { id: 'ws', stage_statuses: {}, artifacts, ...extra }
}

test('step 1 guide moves from generate, to approve, to continue', () => {
  const empty = workspace()
  const first = developmentStepGuide('hypothesis', empty, stageAccessMap(empty))
  assert.equal(first.number, 1)
  assert.equal(first.total, 7)
  assert.equal(first.done, false)
  assert.match(first.todo, /Generate hypotheses/)
  assert.equal(first.next.key, 'solution_design')
  assert.equal(first.next.accessible, false)

  const drafted = workspace({ hypotheses: [{ id: 'h1', status: 'proposed' }] })
  assert.match(developmentStepGuide('hypothesis', drafted, stageAccessMap(drafted)).todo, /approve the one/)

  const approved = workspace({ hypotheses: [{ id: 'h1', status: 'approved' }] })
  const done = developmentStepGuide('hypothesis', approved, stageAccessMap(approved))
  assert.equal(done.done, true)
  assert.equal(done.next.accessible, true)
})

test('a locked step explains which earlier step to finish, in plain words', () => {
  const empty = workspace()
  const locked = developmentStepGuide('solution_design', empty, stageAccessMap(empty))
  assert.equal(locked.blocked, true)
  assert.equal(locked.done, false)
  assert.equal(locked.todo, 'Finish step 1 (what do you expect to find?) first.')
})

test('data step asks for the dataset, then the split, then the computer', () => {
  const access = { experiment_planning: { accessible: true } }
  const model = { model_designs: [{ id: 'm', review_status: 'approved' }] }
  assert.match(developmentStepGuide('experiment_planning', workspace(model), access).todo, /Upload your dataset/)
  const withData = workspace({ ...model, datasets: [{ id: 'd' }] })
  assert.match(developmentStepGuide('experiment_planning', withData, access).todo, /split/)
  const withSplit = workspace({ ...model, datasets: [{ id: 'd' }] }, { selected_dataset_version_id: 'v', selected_dataset_split_id: 's' })
  assert.match(developmentStepGuide('experiment_planning', withSplit, access).todo, /Detect your computer/)
  const ready = workspace({ ...model, datasets: [{ id: 'd' }] }, { selected_dataset_version_id: 'v', selected_dataset_split_id: 's', selected_environment_id: 'e' })
  assert.equal(developmentStepGuide('experiment_planning', ready, access).done, true)
})

test('last step points to writing the paper; dashboards have guidance', () => {
  const finished = workspace({ experiments: [{ id: 'x' }], evaluations: [{ id: 'e' }] })
  const last = developmentStepGuide('evaluation', finished, { evaluation: { accessible: true } })
  assert.equal(last.done, true)
  assert.equal(last.next, null)
  assert.equal(developmentStepGuide('unknown', finished), null)

  assert.match(dashboardGuide('experiments', { experiments: 0 }).todo, /step 7 of Plan & build/)
  assert.match(dashboardGuide('evaluations', { evaluations: 0 }).todo, /step 7 of Plan & build/)
  assert.match(dashboardGuide('manuscripts', { manuscripts: 0 }).todo, /New manuscript/)
  assert.equal(dashboardGuide('other'), null)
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

test('StepGuide shows the to-do, and a continue button only when the step is done', async () => {
  const StepGuide = (await viteServer.ssrLoadModule('/src/components/journey/StepGuide.jsx')).default
  const empty = workspace()
  const pending = renderToStaticMarkup(React.createElement(StepGuide, { guide: developmentStepGuide('hypothesis', empty, stageAccessMap(empty)), onNext: () => {} }))
  assert.match(pending, /Step 1 of 7: What do you expect to find\?/)
  assert.match(pending, /What to do now:/)
  assert.doesNotMatch(pending, /Continue to step/)

  const approved = workspace({ hypotheses: [{ id: 'h1', status: 'approved' }] })
  const done = renderToStaticMarkup(React.createElement(StepGuide, { guide: developmentStepGuide('hypothesis', approved, stageAccessMap(approved)), onNext: () => {} }))
  assert.match(done, /Continue to step 2: Choose your approach/)

  assert.equal(renderToStaticMarkup(React.createElement(StepGuide, { guide: null })), '')
})
