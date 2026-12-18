import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let viteServer
let ExperimentMetricsPanel
let ExperimentArtifactsPanel
let ReproducibilityPanel
let ExperimentComparisonView
let ExperimentRunDetails
let ExperimentLineageGraph

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  ExperimentMetricsPanel = (await viteServer.ssrLoadModule('/src/components/experiments/ExperimentMetricsPanel.jsx')).default
  ExperimentArtifactsPanel = (await viteServer.ssrLoadModule('/src/components/experiments/ExperimentArtifactsPanel.jsx')).default
  ReproducibilityPanel = (await viteServer.ssrLoadModule('/src/components/experiments/ReproducibilityPanel.jsx')).default
  ExperimentComparisonView = (await viteServer.ssrLoadModule('/src/components/experiments/ExperimentComparisonView.jsx')).default
  ExperimentRunDetails = (await viteServer.ssrLoadModule('/src/components/experiments/ExperimentRunDetails.jsx')).default
  ExperimentLineageGraph = (await viteServer.ssrLoadModule('/src/components/experiments/ExperimentLineageGraph.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

test('ExperimentMetricsPanel shows honest empty state with zero fabricated metrics', () => {
  const html = renderToStaticMarkup(
    React.createElement(ExperimentMetricsPanel, { run: null, metrics: [], onRecordMetric: async () => {} })
  )
  assert.match(html, /No measured metrics recorded/)
  assert.doesNotMatch(html, /99\.9%/)
})

test('ExperimentArtifactsPanel displays empty state when no run artifacts exist', () => {
  const html = renderToStaticMarkup(
    React.createElement(ExperimentArtifactsPanel, { artifacts: [] })
  )
  assert.match(html, /No artifacts registered/)
})

test('ReproducibilityPanel renders fingerprint, dimensions, missing fields, and explicit limitations', () => {
  const html = renderToStaticMarkup(
    React.createElement(ReproducibilityPanel, {
      runId: 'run-1',
      manifestRecord: {
        fingerprint_sha256: 'abc123fingerprint',
        dimensions: { configuration_reproducibility: 'captured', environment_reproducibility: 'metadata_only_missing_image_digest' },
        missing_fields: ['environment.container_image_digest'],
        limitations: ['Fingerprint verifies input identity only; kernels may vary across hardware.'],
      },
      onVerify: async () => ({ verified: true }),
    })
  )
  assert.match(html, /abc123fingerprint/)
  assert.match(html, /environment\.container_image_digest/)
  assert.match(html, /Fingerprint verifies input identity only/)
})

test('ExperimentComparisonView renders compatibility warnings and Missing cells honestly', () => {
  const html = renderToStaticMarkup(
    React.createElement(ExperimentComparisonView, {
      compareIds: ['e1', 'e2'],
      comparing: false,
      onRunComparison: () => {},
      comparisonResult: {
        compatibility_warnings: ['Selected runs use different dataset split IDs.'],
        targets: [
          { experiment_id: 'e1', experiment_name: 'Exp A', run_id: 'r1', run_number: 1, status: 'succeeded', config_version_number: 1, optimizer: 'adam', learning_rate: 0.001, random_seed: 42, duration_seconds: 1.5 },
          { experiment_id: 'e2', experiment_name: 'Exp B', run_id: 'r2', run_number: 1, status: 'succeeded', config_version_number: 1, optimizer: 'sgd', learning_rate: 0.01, random_seed: 7, duration_seconds: null },
        ],
        metric_matrix: [
          {
            metric_name: 'val_acc',
            dataset_split: 'validation',
            values_by_target: {
              r1: { value: 0.91, unit: '' },
              r2: null,
            },
          },
        ],
      },
    })
  )
  assert.match(html, /Incompatible Evaluation Conditions Detected/)
  assert.match(html, /Selected runs use different dataset split IDs/)
  assert.match(html, /0\.91/)
  assert.match(html, /Missing/)
})

test('ExperimentRunDetails and ExperimentLineageGraph render safely', () => {
  const runHtml = renderToStaticMarkup(
    React.createElement(ExperimentRunDetails, {
      run: { id: 'r1', run_number: 2, status: 'failed', execution_job_id: 'job-xyz', execution_job: { exit_code: 1, failure_category: 'process_failed', error_summary: 'OOM' } },
      logs: [{ stream: 'stderr', content: 'Out of memory' }],
      onRefreshRun: () => {},
    })
  )
  assert.match(runHtml, /RUN-002 Details/)
  assert.match(runHtml, /Out of memory/)

  const linHtml = renderToStaticMarkup(
    React.createElement(ExperimentLineageGraph, {
      experimentId: 'e2',
      experiments: [{ id: 'e1', name: 'Baseline Exp' }, { id: 'e2', name: 'Ablation Exp' }],
      lineage: { parents: [{ id: 'ed1', parent_experiment_id: 'e1', relationship_type: 'ablation', rationale: 'Test smaller lr' }], children: [] },
      onAddLineage: async () => {},
    })
  )
  assert.match(linHtml, /Baseline Exp/)
  assert.match(linHtml, /ablation/)
})
