import { Bug } from 'lucide-react'

export default function ErrorAnalysisDashboard({
  evaluation,
  report,
  onRunErrorAnalysis,
}) {
  const summary = report?.summary_json || {}
  const groups = summary.group_breakdown || {}

  return (
    <section className="ws-card p-5 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Bug size={15} style={{ color: 'var(--ws-error)' }} />
          <h3 className="text-sm font-semibold ws-title">Sample-Level & Pseudonymous Group Error Analysis</h3>
        </div>
        {evaluation && (
          <button
            type="button"
            onClick={() => onRunErrorAnalysis(evaluation.id)}
            className="ws-btn-secondary px-3 py-1 text-xs"
            style={{ color: 'var(--ws-error)' }}
          >
            Inspect Errors
          </button>
        )}
      </div>

      {!report ? (
        <p className="ws-muted">
          Inspect an evaluation&apos;s verified predictions to trace real misclassifications, WER edit breakdowns, and pseudonymous group rates.
        </p>
      ) : (
        <div className="space-y-3">
          <div className="grid gap-2.5 sm:grid-cols-3">
            <div className="ws-card-inset p-3">
              <p className="ws-muted">Total Errors / Samples</p>
              <p className="mt-1 font-mono ws-title">{summary.error_count} / {summary.total_samples}</p>
            </div>
            <div className="ws-card-inset p-3">
              <p className="ws-muted">Group Breakdown Field</p>
              <p className="mt-1 ws-title">{report.group_by_field}</p>
            </div>
            {summary.speech_error_breakdown && (
              <div className="ws-card-inset p-3">
                <p className="ws-muted">ASR Edits (Sub / Del / Ins)</p>
                <p className="mt-1 font-mono ws-title">
                  {summary.speech_error_breakdown.substitutions} / {summary.speech_error_breakdown.deletions} / {summary.speech_error_breakdown.insertions}
                </p>
              </div>
            )}
          </div>

          {Object.keys(groups).length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead>
                  <tr className="border-b ws-border-subtle ws-muted">
                    <th className="py-1.5 pr-3">Pseudonymous Group</th>
                    <th className="py-1.5 pr-3">Samples</th>
                    <th className="py-1.5 pr-3">Errors</th>
                    <th className="py-1.5">Error Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(groups).map(([grp, st]) => (
                    <tr key={grp} className="border-b ws-border-subtle ws-title">
                      <td className="py-1.5 pr-3 font-medium">{grp}</td>
                      <td className="py-1.5 pr-3">{st.total_samples}</td>
                      <td className="py-1.5 pr-3">{st.error_count}</td>
                      <td className="py-1.5 font-mono">{(Number(st.error_rate) * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {report.examples?.length > 0 && (
            <div className="space-y-1.5">
              <p className="font-semibold ws-title">Observed Failing Samples (traced to prediction artifact)</p>
              {report.examples.slice(0, 5).map((ex) => (
                <div key={ex.sample_id} className="ws-card-inset p-2.5 font-mono text-[11px] ws-muted">
                  [{ex.sample_id}] ({ex.group}) pred={JSON.stringify(ex.prediction)} vs truth={JSON.stringify(ex.ground_truth)}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
