import { useState } from 'react'

export default function ManuscriptDiffViewer({ versions = [], comparison, onCompare, busy = false }) {
  const [baseId, setBaseId] = useState('')
  const [targetId, setTargetId] = useState('')

  const effectiveBaseId = baseId || (versions.length >= 2 ? versions[1].id : (versions[0]?.id || ''))
  const effectiveTargetId = targetId || (versions[0]?.id || '')

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold ws-title">Version Diff Comparison</h4>
        <div className="flex flex-wrap items-center gap-2">
          <select value={effectiveBaseId} onChange={(e) => setBaseId(e.target.value)} className="ws-select w-auto py-1 text-xs">
            {versions.map((v) => <option key={v.id} value={v.id}>Base v{v.version_number}</option>)}
          </select>
          <select value={effectiveTargetId} onChange={(e) => setTargetId(e.target.value)} className="ws-select w-auto py-1 text-xs">
            {versions.map((v) => <option key={v.id} value={v.id}>Target v{v.version_number}</option>)}
          </select>
          <button
            type="button"
            disabled={busy || !effectiveBaseId || !effectiveTargetId}
            onClick={() => onCompare(effectiveBaseId, effectiveTargetId)}
            className="ws-btn-secondary px-2.5 py-1 text-xs"
          >
            Compare
          </button>
        </div>
      </div>

      {comparison && (
        <div className="space-y-2">
          {comparison.evidence_changed && (
            <div className="ws-alert-warning">
              Underlying project evidence snapshot changed between these versions.
            </div>
          )}
          {(comparison.section_diffs || []).map((sd) => (
            <div key={sd.section_type} className="ws-card-inset p-2.5">
              <div className="flex items-center justify-between">
                <span className="font-medium ws-title">{sd.heading}</span>
                <span className="ws-badge text-[10px]">{sd.change_type}</span>
              </div>
              {sd.unified_diff?.length > 0 && (
                <pre className="ws-scrollbar mt-1 max-h-32 overflow-auto whitespace-pre-wrap font-mono text-[11px] ws-muted">
                  {sd.unified_diff.join('\n')}
                </pre>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
