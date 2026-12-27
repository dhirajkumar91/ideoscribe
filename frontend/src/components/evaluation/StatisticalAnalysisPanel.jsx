import { Sigma } from 'lucide-react'
import { useState } from 'react'
import ConfidenceIntervalChart from './ConfidenceIntervalChart'

export default function StatisticalAnalysisPanel({
  candidateEvaluation,
  availableBaselines,
  latestReport,
  onRunStatisticalTest,
}) {
  const [baselineId, setBaselineId] = useState('')
  const [metricName, setMetricName] = useState('accuracy')
  const [testMethod, setTestMethod] = useState('')
  const [correction, setCorrection] = useState('holm')
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)

  async function handleRun(event) {
    event.preventDefault()
    if (!candidateEvaluation || !baselineId) return
    setError('')
    setRunning(true)
    try {
      await onRunStatisticalTest(candidateEvaluation.id, {
        baseline_evaluation_id: baselineId,
        metric_name: metricName.trim(),
        test_method: testMethod || null,
        multiple_testing_correction: correction,
      })
    } catch (err) {
      setError(err.message || 'Statistical test failed.')
    } finally {
      setRunning(false)
    }
  }

  return (
    <section className="ws-card p-5 space-y-4 text-xs">
      <div className="flex items-center gap-2">
        <Sigma size={15} style={{ color: 'var(--ws-accent)' }} />
        <h3 className="text-sm font-semibold ws-title">Is the difference real? (significance and effect size)</h3>
      </div>

      <form onSubmit={handleRun} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5 items-end">
        {error && <p className="sm:col-span-2 lg:col-span-5 ws-alert-error">{error}</p>}
        <label className="space-y-1">
          <span className="ws-label">Baseline evaluation</span>
          <select required value={baselineId} onChange={(e) => setBaselineId(e.target.value)} className="ws-select text-xs">
            <option value="">Baseline evaluation…</option>
            {availableBaselines.filter((b) => b.id !== candidateEvaluation?.id).map((b) => (
              <option key={b.id} value={b.id}>Eval {b.id.slice(0, 8)} ({b.split_name}, n={b.sample_count})</option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span className="ws-label">Metric</span>
          <input required value={metricName} onChange={(e) => setMetricName(e.target.value)} placeholder="Metric (accuracy, wer)" className="ws-input text-xs" />
        </label>
        <label className="space-y-1">
          <span className="ws-label">Statistical test</span>
          <select value={testMethod} onChange={(e) => setTestMethod(e.target.value)} className="ws-select text-xs">
            <option value="">Auto-select valid test</option>
            <option value="paired_t_test">Paired t-test</option>
            <option value="wilcoxon_signed_rank">Wilcoxon signed-rank</option>
            <option value="mcnemar">McNemar (binary paired)</option>
            <option value="independent_t_test">Independent Welch t-test</option>
            <option value="mann_whitney_u">Mann-Whitney U</option>
            <option value="permutation_test">Permutation test</option>
            <option value="bootstrap_ci">Bootstrap CI</option>
          </select>
        </label>
        <label className="space-y-1">
          <span className="ws-label">Multiple testing</span>
          <select value={correction} onChange={(e) => setCorrection(e.target.value)} className="ws-select text-xs">
            <option value="holm">Holm correction</option>
            <option value="benjamini_hochberg">Benjamini-Hochberg FDR</option>
            <option value="none">No correction</option>
          </select>
        </label>
        <button type="submit" disabled={!candidateEvaluation || !baselineId || running} className="ws-btn-primary h-[36px] text-xs">
          {running ? 'Testing…' : 'Run Statistical Test'}
        </button>
      </form>

      {latestReport ? (
        <div className="space-y-2.5">
          <div className="grid gap-2.5 sm:grid-cols-4">
            <div className="ws-card-inset p-3">
              <p className="ws-muted">Method (Paired: {String(latestReport.paired)})</p>
              <p className="mt-1 font-medium ws-title">{latestReport.test_method}</p>
            </div>
            <div className="ws-card-inset p-3">
              <p className="ws-muted">p-value / Adjusted</p>
              <p className="mt-1 font-mono ws-title">
                {latestReport.p_value != null ? Number(latestReport.p_value).toExponential(3) : '—'}
                {latestReport.adjusted_p_value != null ? ` / ${Number(latestReport.adjusted_p_value).toExponential(3)}` : ''}
              </p>
            </div>
            <div className="ws-card-inset p-3">
              <p className="ws-muted">Effect Size (Cohen d / Cliff)</p>
              <p className="mt-1 font-mono ws-title">
                {latestReport.effect_size?.cohens_d != null ? Number(latestReport.effect_size.cohens_d).toFixed(3) : '—'} ({latestReport.effect_size?.magnitude_label})
              </p>
            </div>
            <div className="ws-card-inset p-3">
              <p className="ws-muted">Significant (α={latestReport.alpha})</p>
              <p
                className="mt-1 font-semibold"
                style={{ color: latestReport.statistically_significant ? 'var(--ws-success)' : 'var(--ws-text-secondary)' }}
              >
                {latestReport.statistically_significant ? 'Yes' : 'No'}
              </p>
            </div>
          </div>

          <ConfidenceIntervalChart
            candidateCi={latestReport.candidate_ci}
            diffCi={latestReport.confidence_interval}
            metricName={latestReport.metric_name}
          />

          <div className="ws-card-inset p-3 text-[11px] ws-muted space-y-1">
            <p className="font-semibold ws-title">Assumptions & Limitations:</p>
            {(latestReport.assumptions || []).map((a) => <p key={a}>• {a}</p>)}
            {(latestReport.limitations || []).map((l) => <p key={l}>• {l}</p>)}
          </div>
        </div>
      ) : (
        <p className="ws-muted">Run a statistical test above using sample-level scores to quantify uncertainty and significance.</p>
      )}
    </section>
  )
}
