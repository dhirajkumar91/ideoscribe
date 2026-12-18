import { useState } from 'react'
import { GitCompareArrows } from 'lucide-react'
import MetricComparisonPanel from './MetricComparisonPanel'

export default function ModelComparisonDashboard({
  availableEvaluations,
  comparison,
  onCompare,
}) {
  const [selectedIds, setSelectedIds] = useState([])
  const [pubLabel, setPubLabel] = useState('')
  const [pubDataset, setPubDataset] = useState('')
  const [pubMetricName, setPubMetricName] = useState('accuracy')
  const [pubMetricValue, setPubMetricValue] = useState('')
  const [pubDoi, setPubDoi] = useState('')

  function toggleId(id) {
    setSelectedIds((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id])
  }

  function handleRun() {
    const published = pubLabel.trim() && pubMetricValue !== ''
      ? [{
          label: pubLabel.trim(),
          dataset_name: pubDataset.trim() || 'Published benchmark',
          doi: pubDoi.trim(),
          split_name: 'test',
          metrics: { [pubMetricName.trim()]: Number(pubMetricValue) },
          verified_by_researcher: true,
        }]
      : []
    onCompare({ evaluation_ids: selectedIds, published_baselines: published })
  }

  return (
    <section className="ws-card space-y-4 p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b ws-border-subtle pb-2.5">
        <div className="flex items-center gap-2">
          <GitCompareArrows size={15} style={{ color: 'var(--ws-accent)' }} />
          <h3 className="text-sm font-semibold ws-title">Model &amp; External Baseline Comparison</h3>
        </div>
        <button
          type="button"
          onClick={handleRun}
          disabled={selectedIds.length + (pubLabel.trim() && pubMetricValue !== '' ? 1 : 0) < 2}
          className="ws-btn-primary px-3.5 text-xs"
        >
          Compare Models
        </button>
      </div>

      <div className="flex flex-wrap gap-2">
        {availableEvaluations.map((ev) => (
          <label key={ev.id} className="ws-card-inset inline-flex items-center gap-2 px-3 py-1.5 ws-title">
            <input type="checkbox" className="ws-checkbox" checked={selectedIds.includes(ev.id)} onChange={() => toggleId(ev.id)} />
            <span>Eval {ev.id.slice(0, 8)} ({ev.split_name}, n={ev.sample_count})</span>
          </label>
        ))}
      </div>

      <div className="space-y-2 border-t ws-border-subtle pt-3">
        <p className="text-[11px] font-medium uppercase tracking-wide ws-subtle-text">
          Optional External Published Baseline
        </p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label className="ws-label" htmlFor="cmp-pub-label">Paper Label</label>
            <input id="cmp-pub-label" placeholder="e.g., Wav2Vec2-XLSR" value={pubLabel} onChange={(e) => setPubLabel(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cmp-pub-doi">DOI / Identifier</label>
            <input id="cmp-pub-doi" placeholder="10.1109/..." value={pubDoi} onChange={(e) => setPubDoi(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cmp-pub-ds">Dataset Name</label>
            <input id="cmp-pub-ds" placeholder="e.g., TORGO" value={pubDataset} onChange={(e) => setPubDataset(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cmp-pub-mname">Metric Name</label>
            <input id="cmp-pub-mname" placeholder="accuracy" value={pubMetricName} onChange={(e) => setPubMetricName(e.target.value)} className="ws-input w-full" />
          </div>
          <div>
            <label className="ws-label" htmlFor="cmp-pub-mval">Metric Value</label>
            <input id="cmp-pub-mval" type="number" step="any" placeholder="0.00" value={pubMetricValue} onChange={(e) => setPubMetricValue(e.target.value)} className="ws-input w-full" />
          </div>
        </div>
      </div>

      <MetricComparisonPanel comparison={comparison} />
    </section>
  )
}
