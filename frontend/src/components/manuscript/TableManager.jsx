import { useState } from 'react'

export default function TableManager({ artifacts = [], onGenerateTable, busy = false }) {
  const [tableType, setTableType] = useState('main_evaluation_results')
  const tables = artifacts.filter((a) => a.artifact_kind === 'table')

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold ws-title">Publication Tables (Markdown & LaTeX)</h4>
        <div className="flex items-center gap-2">
          <select
            value={tableType}
            onChange={(e) => setTableType(e.target.value)}
            className="ws-select w-auto py-1 text-xs"
          >
            <option value="main_evaluation_results">Main Evaluation Results</option>
            <option value="baseline_comparison">Baseline Comparison</option>
            <option value="statistical_significance">Statistical Significance</option>
            <option value="ablation_results">Ablation Results</option>
            <option value="robustness_results">Robustness Results</option>
            <option value="related_work_comparison">Related Work Comparison</option>
            <option value="dataset_statistics">Dataset Statistics</option>
            <option value="architecture_specification">Architecture Specification</option>
            <option value="hyperparameter_configuration">Hyperparameters</option>
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => onGenerateTable({ table_type: tableType })}
            className="ws-btn-secondary px-2.5 py-1 text-xs"
          >
            Generate Table
          </button>
        </div>
      </div>

      {!tables.length ? (
        <div className="ws-muted">No tables generated yet.</div>
      ) : (
        <div className="space-y-2">
          {tables.map((tab) => (
            <div key={tab.id} className="ws-card-inset space-y-1.5 p-2.5">
              <div className="font-medium ws-title">{tab.title}</div>
              <pre className="ws-scrollbar max-h-40 overflow-auto whitespace-pre-wrap rounded border ws-border-subtle p-2 font-mono text-[11px] ws-title" style={{ backgroundColor: 'var(--ws-panel)' }}>
                {tab.rendered_markdown}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
