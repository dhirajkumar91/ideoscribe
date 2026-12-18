import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let viteServer
let MetricResultsPanel
let MetricComparisonPanel
let ConfidenceIntervalChart
let StatisticalAnalysisPanel
let AblationStudyDashboard
let ErrorAnalysisDashboard
let RobustnessEvaluationPanel
let OptimizationTrialTable
let OptimizationProposalCard
let EvaluationReportViewer

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  MetricResultsPanel = (await viteServer.ssrLoadModule('/src/components/evaluation/MetricResultsPanel.jsx')).default
  MetricComparisonPanel = (await viteServer.ssrLoadModule('/src/components/evaluation/MetricComparisonPanel.jsx')).default
  ConfidenceIntervalChart = (await viteServer.ssrLoadModule('/src/components/evaluation/ConfidenceIntervalChart.jsx')).default
  StatisticalAnalysisPanel = (await viteServer.ssrLoadModule('/src/components/evaluation/StatisticalAnalysisPanel.jsx')).default
  AblationStudyDashboard = (await viteServer.ssrLoadModule('/src/components/evaluation/AblationStudyDashboard.jsx')).default
  ErrorAnalysisDashboard = (await viteServer.ssrLoadModule('/src/components/evaluation/ErrorAnalysisDashboard.jsx')).default
  RobustnessEvaluationPanel = (await viteServer.ssrLoadModule('/src/components/evaluation/RobustnessEvaluationPanel.jsx')).default
  OptimizationTrialTable = (await viteServer.ssrLoadModule('/src/components/evaluation/OptimizationTrialTable.jsx')).default
  OptimizationProposalCard = (await viteServer.ssrLoadModule('/src/components/evaluation/OptimizationProposalCard.jsx')).default
  EvaluationReportViewer = (await viteServer.ssrLoadModule('/src/components/evaluation/EvaluationReportViewer.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

test('MetricResultsPanel shows honest empty state and renders real sample counts and final test badge', () => {
  const emptyHtml = renderToStaticMarkup(React.createElement(MetricResultsPanel, { evaluation: null }))
  assert.match(emptyHtml, /No verified evaluation computed yet/)

  const popHtml = renderToStaticMarkup(
    React.createElement(MetricResultsPanel, {
      evaluation: {
        id: 'ev1',
        split_name: 'test',
        is_final_test_evaluation: true,
        sample_count: 120,
        metrics: [{ id: 'm1', metric_name: 'wer', metric_value: 0.0912, unit: 'rate', definition_version: 'speech.wer.v1', sample_count: 120 }],
      },
    })
  )
  assert.match(popHtml, /FINAL TEST/)
  assert.match(popHtml, /n = 120 samples/)
  assert.match(popHtml, /0\.0912/)
})

test('MetricComparisonPanel flags compatibility warnings and displays Missing values honestly', () => {
  const html = renderToStaticMarkup(
    React.createElement(MetricComparisonPanel, {
      comparison: {
        compatibility_warnings: ['Evaluations span different dataset splits; cross-split comparisons are incompatible.'],
        targets: [
          { target_id: 'e1', label: 'Baseline', split_name: 'validation' },
          { target_id: 'e2', label: 'DSS', split_name: 'test' },
        ],
        metric_matrix: [{ metric_name: 'wer', values_by_target: { e1: { value: 0.25 }, e2: null } }],
      },
    })
  )
  assert.match(html, /Compatibility Warnings/)
  assert.match(html, /0\.2500/)
  assert.match(html, /Missing/)
})

test('StatisticalAnalysisPanel and ConfidenceIntervalChart display p-values, assumptions, and limitations', () => {
  const ciHtml = renderToStaticMarkup(
    React.createElement(ConfidenceIntervalChart, {
      diffCi: { method: 'bootstrap_percentile', estimate: -0.15, lower: -0.22, upper: -0.08 },
      metricName: 'wer',
    })
  )
  assert.match(ciHtml, /bootstrap_percentile/)
  assert.match(ciHtml, /-0\.1500/)

  const statHtml = renderToStaticMarkup(
    React.createElement(StatisticalAnalysisPanel, {
      candidateEvaluation: { id: 'e2' },
      availableBaselines: [{ id: 'e1', split_name: 'validation', sample_count: 40 }],
      onRunStatisticalTest: async () => {},
      latestReport: {
        metric_name: 'wer',
        test_method: 'paired_t_test',
        paired: true,
        p_value: 0.002,
        adjusted_p_value: 0.004,
        alpha: 0.05,
        statistically_significant: true,
        effect_size: { cohens_d: -1.1, magnitude_label: 'large' },
        confidence_interval: { method: 'bootstrap_percentile', estimate: -0.15, lower: -0.22, upper: -0.08 },
        assumptions: ['Paired samples on identical validation split'],
        limitations: ['Does not establish causal mechanism'],
      },
    })
  )
  assert.match(statHtml, /paired_t_test/)
  assert.match(statHtml, /Paired samples on identical validation split/)
})

test('Ablation, ErrorAnalysis, Robustness, Optimization, Proposal, and Report panels render safely', () => {
  const ablHtml = renderToStaticMarkup(React.createElement(AblationStudyDashboard, { studies: [] }))
  assert.match(ablHtml, /No ablation studies/)

  const errHtml = renderToStaticMarkup(
    React.createElement(ErrorAnalysisDashboard, {
      evaluation: { id: 'e1' },
      onRunErrorAnalysis: () => {},
      report: {
        group_by_field: 'speaker_id',
        summary_json: { total_samples: 4, error_count: 1, speech_error_breakdown: { substitutions: 1, deletions: 0, insertions: 0 }, group_breakdown: { spk_01: { total_samples: 2, error_count: 1, error_rate: 0.5 } } },
        examples: [{ sample_id: 's1', group: 'spk_01', prediction: 'a', ground_truth: 'b' }],
      },
    })
  )
  assert.match(errHtml, /spk_01/)
  assert.match(errHtml, /50\.0%/)

  const rbHtml = renderToStaticMarkup(React.createElement(RobustnessEvaluationPanel, { robustnessEvaluations: [] }))
  assert.match(rbHtml, /Original source datasets remain immutable/)

  const hpoHtml = renderToStaticMarkup(React.createElement(OptimizationTrialTable, { trials: [{ id: 't1', trial_number: 1, status: 'queued', rung_epoch_limit: 10, bracket: 0, objective_value: null, params: { learning_rate: 0.001 } }] }))
  assert.match(hpoHtml, /#1/)
  assert.match(hpoHtml, /Pending/)

  const propHtml = renderToStaticMarkup(
    React.createElement(OptimizationProposalCard, {
      proposal: { id: 'p1', title: 'Reduce LR', category: 'learning_rate_adjustment', approval_status: 'pending', expected_effect_hypothesis: 'Lower variance', reasoning: 'Unstable peaks', proposed_change: { learning_rate: 0.0005 } },
      onApprove: () => {},
      onReject: () => {},
    })
  )
  assert.match(propHtml, /Hypothesis \(untested\)/)
  assert.match(propHtml, /Approve &amp; Version Config/)

  const repHtml = renderToStaticMarkup(
    React.createElement(EvaluationReportViewer, {
      evaluationId: 'ev1',
      reportRecord: { report_json: { reproducibility_fingerprint: 'fp999', warnings: ['Final test'], limitations: ['Sample-bound'] } },
      onGenerateReport: () => {},
      onExport: () => {},
    })
  )
  assert.match(repHtml, /fp999/)
})
