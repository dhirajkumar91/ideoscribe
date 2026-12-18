import { Play } from 'lucide-react'
import { useState } from 'react'

const TASK_DEFAULT_METRICS = {
  classification: 'accuracy, macro_f1, precision, recall',
  speech_recognition: 'wer, cer, substitution_count, deletion_count, insertion_count',
  regression: 'mae, rmse, r_squared',
  nlp: 'exact_match, rouge, bleu',
  vision: 'iou, dice',
  tabular: 'accuracy, macro_f1, mae, rmse',
}

export default function EvaluationConfiguration({
  selectedRun,
  onRunEvaluation,
}) {
  const [taskType, setTaskType] = useState('classification')
  const [domainId, setDomainId] = useState('general')
  const [splitName, setSplitName] = useState('validation')
  const [metricsInput, setMetricsInput] = useState(TASK_DEFAULT_METRICS.classification)
  const [allowFinalTest, setAllowFinalTest] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')

  function handleTaskChange(next) {
    setTaskType(next)
    setMetricsInput(TASK_DEFAULT_METRICS[next] || 'accuracy')
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (!selectedRun) return
    setError('')
    setRunning(true)
    try {
      await onRunEvaluation(selectedRun.id, {
        task_type: taskType,
        domain_id: domainId,
        split_name: splitName,
        dataset_split_id: selectedRun.dataset_split_id,
        allow_final_test_evaluation: allowFinalTest,
        selected_metrics: metricsInput.split(',').map((s) => s.trim()).filter(Boolean),
      })
    } catch (err) {
      setError(err.message || 'Evaluation failed.')
    } finally {
      setRunning(false)
    }
  }

  return (
    <section className="ws-card space-y-4 p-4">
      <div className="flex items-center justify-between border-b ws-border-subtle pb-2.5">
        <h3 className="text-sm font-semibold ws-title">Configure Task Evaluation</h3>
        <span className="text-[11px] ws-subtle-text">Verified against execution prediction artifacts</span>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4 text-xs">
        {error && <p className="ws-alert-error rounded-lg px-3 py-2">{error}</p>}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="ws-label" htmlFor="eval-task-type">Task Type</label>
            <select id="eval-task-type" value={taskType} onChange={(e) => handleTaskChange(e.target.value)} className="ws-select w-full">
              <option value="classification">Classification</option>
              <option value="speech_recognition">Speech Recognition (ASR)</option>
              <option value="regression">Regression</option>
              <option value="nlp">NLP</option>
              <option value="vision">Computer Vision</option>
              <option value="tabular">Tabular ML</option>
            </select>
          </div>
          <div>
            <label className="ws-label" htmlFor="eval-domain-plugin">Domain Plugin</label>
            <select id="eval-domain-plugin" value={domainId} onChange={(e) => setDomainId(e.target.value)} className="ws-select w-full">
              <option value="general">general</option>
              <option value="speech">speech</option>
              <option value="tabular_ml">tabular_ml</option>
              <option value="nlp">nlp</option>
              <option value="computer_vision">computer_vision</option>
              <option value="cybersecurity">cybersecurity</option>
            </select>
          </div>
          <div>
            <label className="ws-label" htmlFor="eval-split-name">Approved Split</label>
            <select id="eval-split-name" value={splitName} onChange={(e) => setSplitName(e.target.value)} className="ws-select w-full">
              <option value="validation">validation</option>
              <option value="test">test (held-out final)</option>
            </select>
          </div>
          <div>
            <label className="ws-label" htmlFor="eval-metrics-input">Metrics (comma-separated)</label>
            <input id="eval-metrics-input" value={metricsInput} onChange={(e) => setMetricsInput(e.target.value)} className="ws-input w-full" />
          </div>
        </div>

        {splitName === 'test' && (
          <label className="ws-alert-warning flex items-center gap-2 rounded-lg p-2.5 text-xs">
            <input type="checkbox" className="ws-checkbox" checked={allowFinalTest} onChange={(e) => setAllowFinalTest(e.target.checked)} />
            <span>Confirm final held-out test evaluation (never use test-set metrics for HPO or iterative tuning).</span>
          </label>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={!selectedRun || running || (splitName === 'test' && !allowFinalTest)}
            className="ws-btn-primary inline-flex items-center gap-1.5 px-4 text-xs"
          >
            <Play size={13} /> {running ? 'Computing Verified Metrics…' : 'Evaluate Predictions'}
          </button>
        </div>
      </form>
    </section>
  )
}
