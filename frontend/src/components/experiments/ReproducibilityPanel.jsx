import { ShieldCheck } from 'lucide-react'
import { useState } from 'react'

export default function ReproducibilityPanel({
  runId,
  manifestRecord,
  onVerify,
}) {
  const [verification, setVerification] = useState(null)
  const [error, setError] = useState('')
  const [verifying, setVerifying] = useState(false)

  async function handleVerify() {
    if (!runId) return
    setError('')
    setVerifying(true)
    try {
      const res = await onVerify(runId)
      setVerification(res)
    } catch (err) {
      setError(err.message || 'Verification failed.')
    } finally {
      setVerifying(false)
    }
  }

  if (!manifestRecord) {
    return (
      <section className="ws-card p-4 text-xs ws-muted">
        Select a run to inspect its captured reproducibility provenance manifest.
      </section>
    )
  }

  const dims = manifestRecord.dimensions || {}
  const missing = manifestRecord.missing_fields || []
  const limitations = manifestRecord.limitations || []

  return (
    <section className="ws-card space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldCheck size={15} style={{ color: 'var(--ws-success)' }} />
          <h3 className="text-sm font-semibold ws-title">Can this run be repeated?</h3>
        </div>
        <button
          type="button"
          onClick={handleVerify}
          disabled={verifying}
          className="ws-btn-secondary !min-h-8 px-3 text-xs font-medium"
        >
          {verifying ? 'Verifying Checksums…' : 'Verify Provenance Integrity'}
        </button>
      </div>

      <p className="font-mono text-[11px]" style={{ color: 'var(--ws-accent)' }}>
        Fingerprint SHA-256: {manifestRecord.fingerprint_sha256}
      </p>

      <div className="grid gap-2 text-xs sm:grid-cols-2 lg:grid-cols-3">
        {Object.entries(dims).map(([key, val]) => (
          <div key={key} className="ws-card-inset p-2.5">
            <p className="text-[11px] ws-muted">{key.replaceAll('_', ' ')}</p>
            <p className="mt-0.5 font-medium ws-title">{String(val)}</p>
          </div>
        ))}
      </div>

      {missing.length > 0 && (
        <div className="ws-alert-warning rounded-lg p-3 text-xs">
          <p className="font-semibold">Missing / Incomplete Provenance Fields:</p>
          <ul className="mt-1 list-disc pl-4">
            {missing.map((item) => <li key={item}>{item}</li>)}
          </ul>
        </div>
      )}

      {limitations.length > 0 && (
        <div className="ws-card-inset space-y-1 p-3 text-[11px] ws-muted">
          <p className="font-semibold ws-title">Explicit Reproducibility Scope &amp; Limitations:</p>
          {limitations.map((line) => <p key={line}>• {line}</p>)}
        </div>
      )}

      {error && <p className="text-xs" style={{ color: 'var(--ws-error)' }}>{error}</p>}
      {verification && (
        <div className={`${verification.verified ? 'ws-alert-success' : 'ws-alert-error'} rounded-lg p-3 text-xs`}>
          <p className="font-semibold">
            {verification.verified ? 'Checksum Verification Passed' : `Checksum Verification Failed (${verification.mismatch_count} mismatches)`}
          </p>
          {verification.mismatches?.length > 0 && (
            <ul className="mt-1 list-disc pl-4">
              {verification.mismatches.map((m, idx) => <li key={idx}>{m.field}: {m.reason}</li>)}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
