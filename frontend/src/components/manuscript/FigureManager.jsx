import { useState } from 'react'

export default function FigureManager({ artifacts = [], onGenerateFigure, busy = false }) {
  const [figureType, setFigureType] = useState('metric_comparison')
  const figures = artifacts.filter((a) => a.artifact_kind === 'figure')

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold ws-title">Figures (Source-Traceable SVG)</h4>
        <div className="flex items-center gap-2">
          <select
            value={figureType}
            onChange={(e) => setFigureType(e.target.value)}
            className="ws-select w-auto py-1 text-xs"
          >
            <option value="metric_comparison">Metric Comparison</option>
            <option value="confidence_intervals">Confidence Intervals</option>
            <option value="ablation_comparison">Ablation Comparison</option>
            <option value="robustness_comparison">Robustness Comparison</option>
            <option value="dataset_distribution">Dataset Distribution</option>
            <option value="error_distribution">Error Distribution</option>
            <option value="model_architecture">Model Architecture (Illustrative)</option>
            <option value="research_workflow">Research Workflow (Illustrative)</option>
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => onGenerateFigure({ figure_type: figureType })}
            className="ws-btn-secondary px-2.5 py-1 text-xs"
          >
            Generate Figure
          </button>
        </div>
      </div>

      {!figures.length ? (
        <div className="ws-muted">No figures generated yet.</div>
      ) : (
        <div className="space-y-2">
          {figures.map((fig) => (
            <div key={fig.id} className="ws-card-inset p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium ws-title">{fig.title}</span>
                {fig.illustrative && (
                  <span
                    className="rounded-full px-2 py-0.5 text-[10px] font-medium"
                    style={{ backgroundColor: 'color-mix(in srgb, var(--ws-warning) 16%, transparent)', color: 'var(--ws-warning)' }}
                  >
                    Illustrative
                  </span>
                )}
              </div>
              <p className="mt-1 ws-title">{fig.caption}</p>
              <div className="mt-1 text-[10px] ws-muted">
                Sources: {(fig.source_artifact_ids || []).join(', ')} | Checksum: {fig.checksum?.slice(0, 12)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
