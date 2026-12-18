import { Download, FileText } from 'lucide-react'

export default function EvaluationReportViewer({
  evaluationId,
  reportRecord,
  exportedContent,
  onGenerateReport,
  onExport,
}) {
  const report = reportRecord?.report_json || null

  return (
    <section className="ws-card p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileText size={15} style={{ color: 'var(--ws-success)' }} />
          <h3 className="text-sm font-semibold ws-title">Structured Evidence Report</h3>
        </div>
        {evaluationId && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => onGenerateReport(evaluationId)}
              className="ws-btn-primary px-3 py-1.5 text-xs"
            >
              Build Report
            </button>
            <button
              type="button"
              onClick={() => onExport(evaluationId, 'json')}
              className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
            >
              <Download size={12} /> JSON
            </button>
            <button
              type="button"
              onClick={() => onExport(evaluationId, 'markdown')}
              className="ws-btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
            >
              <Download size={12} /> Markdown
            </button>
          </div>
        )}
      </div>

      {!report ? (
        <p className="ws-muted">Build a structured report to bundle verified metrics, statistical tests, error counts, robustness results, and reproducibility fingerprint.</p>
      ) : (
        <div className="ws-card-inset p-3 space-y-2">
          <p className="font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>
            Reproducibility Fingerprint: {report.reproducibility_fingerprint || 'unavailable'}
          </p>
          {(report.warnings || []).map((w) => (
            <p key={w} style={{ color: 'var(--ws-warning)' }}>⚠ {w}</p>
          ))}
          {(report.limitations || []).map((l) => (
            <p key={l} className="ws-muted">• {l}</p>
          ))}
        </div>
      )}

      {exportedContent && (
        <pre className="ws-card-inset ws-scrollbar max-h-48 overflow-y-auto whitespace-pre-wrap p-3 font-mono text-[11px] ws-title">
          {exportedContent}
        </pre>
      )}
    </section>
  )
}
