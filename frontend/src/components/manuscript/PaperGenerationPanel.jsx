import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, Circle, ImagePlus, LoaderCircle, Pause, Play, XCircle } from 'lucide-react'
import { addPaperFigures, advancePaper, pausePaper, retryPaper } from '../../services/manuscriptService'

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function StepIcon({ step, current }) {
  if (step.status === 'done') return <CheckCircle2 size={13} style={{ color: 'var(--ws-success, #22c55e)' }} />
  if (step.status === 'failed') return <XCircle size={13} style={{ color: 'var(--ws-danger, #ef4444)' }} />
  if (current) return <LoaderCircle size={13} className="animate-spin" style={{ color: 'var(--ws-accent)' }} />
  return <Circle size={13} className="ws-muted" />
}

// Drives a Gap-to-Paper job: while the job is running it asks the server to run one step at a
// time (each request stays short) and reloads the manuscript after every step, so sections appear
// as they are written. Closing the page simply pauses; opening it again continues.
export default function PaperGenerationPanel({ manuscriptId, state, onProgress }) {
  const [loopError, setLoopError] = useState('')
  const [working, setWorking] = useState(false)
  const [runToken, setRunToken] = useState(0)
  const [actionBusy, setActionBusy] = useState(false)
  const status = state?.status
  // The loop outlives renders; always call the latest callback.
  const onProgressRef = useRef(onProgress)
  useEffect(() => {
    onProgressRef.current = onProgress
  })

  useEffect(() => {
    if (status !== 'running') return undefined
    let cancelled = false
    async function loop() {
      setWorking(true)
      setLoopError('')
      while (!cancelled) {
        try {
          const res = await advancePaper(manuscriptId)
          if (cancelled) break
          await onProgressRef.current?.(res)
          if (res.state?.status !== 'running') break
          if (res.busy) await sleep(4000) // another tab is running this step
        } catch (err) {
          if (!cancelled) setLoopError(err.message || 'A generation step failed.')
          break
        }
      }
      if (!cancelled) setWorking(false)
    }
    loop()
    return () => {
      cancelled = true
    }
  }, [manuscriptId, status, runToken])

  if (!state?.steps) return null

  const steps = state.steps
  const done = steps.filter((s) => s.status === 'done').length
  const percent = Math.round((done / Math.max(steps.length, 1)) * 100)
  const currentId = working ? steps.find((s) => s.status === 'pending')?.id : null
  const recentLog = (state.log || []).slice(-4).reverse()

  async function resume() {
    setActionBusy(true)
    setLoopError('')
    try {
      if (status === 'failed' || status === 'paused') {
        const res = await retryPaper(manuscriptId)
        await onProgress?.(res)
      }
      setRunToken((t) => t + 1)
    } catch (err) {
      setLoopError(err.message || 'Could not resume.')
    } finally {
      setActionBusy(false)
    }
  }

  async function addFigures() {
    setActionBusy(true)
    setLoopError('')
    try {
      const res = await addPaperFigures(manuscriptId)
      await onProgress?.(res)
      setRunToken((t) => t + 1)
    } catch (err) {
      setLoopError(err.message || 'Could not add figures.')
    } finally {
      setActionBusy(false)
    }
  }

  async function pause() {
    setActionBusy(true)
    try {
      const res = await pausePaper(manuscriptId)
      await onProgress?.(res)
    } catch (err) {
      setLoopError(err.message || 'Could not pause.')
    } finally {
      setActionBusy(false)
    }
  }

  const badge = {
    running: 'Writing',
    paused: 'Paused',
    failed: 'Stopped',
    completed: 'Draft ready',
  }[status] || status

  return (
    <div className="ws-card space-y-3 p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="flex items-center gap-2 text-sm font-semibold ws-title">
            Research paper from gap
            <span className={status === 'completed' ? 'ws-badge-accent' : 'ws-badge'}>{badge}</span>
          </h4>
          <p className="text-[11px] ws-muted">
            {done} of {steps.length} steps · Each step runs on its own, so you can leave and come back.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {status === 'running' && !loopError && (
            <button type="button" disabled={actionBusy} onClick={pause} className="ws-btn-secondary px-2.5 py-1 text-xs">
              <Pause size={12} /> Pause
            </button>
          )}
          {(status === 'failed' || status === 'paused' || (status === 'running' && loopError)) && (
            <button type="button" disabled={actionBusy} onClick={resume} className="ws-btn-primary px-2.5 py-1 text-xs">
              <Play size={12} /> Resume
            </button>
          )}
        </div>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full" style={{ backgroundColor: 'var(--ws-border-subtle)' }}>
        <div className="h-full rounded-full transition-all" style={{ width: `${percent}%`, backgroundColor: 'var(--ws-accent)' }} />
      </div>

      {state.project_papers?.unindexed?.length > 0 && (
        <div className="ws-card-inset p-2.5 text-[11px] ws-muted">
          {state.project_papers.unindexed.length === 1 ? 'One PDF in this project was' : `${state.project_papers.unindexed.length} PDFs in this project were`}{' '}
          uploaded from outside the library, so the writer cannot read or cite{' '}
          {state.project_papers.unindexed.length === 1 ? 'it' : 'them'}:{' '}
          <span className="ws-title">{state.project_papers.unindexed.slice(0, 4).join(', ')}{state.project_papers.unindexed.length > 4 ? ', …' : ''}</span>.
          Papers picked in the research chat are used.
        </div>
      )}

      {(loopError || state.error) && (
        <div className="ws-alert-error flex items-start gap-2">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          <span>{loopError || state.error}</span>
        </div>
      )}

      {status === 'completed' && (
        <div className="ws-alert-success">
          The draft is ready{state.citation_summary ? `, citing ${state.citation_summary.cited} library papers` : ''}
          {state.visuals?.length ? `, with ${state.visuals.length} figures and tables (see “Figures & Tables”)` : ''}.
          Read and edit each section below. Under “Review &amp; Export” you can download a draft at any time, or approve it to export the final PDF or DOCX.
        </div>
      )}

      {status === 'completed' && !state.visuals?.length && (
        <div className="ws-card-inset flex flex-wrap items-center justify-between gap-2 p-3">
          <span className="ws-muted">
            This paper has no figures or tables yet. Add them from the notes already taken (2 AI calls; the text is kept,
            and a new version is saved for review).
          </span>
          <button type="button" disabled={actionBusy} onClick={addFigures} className="ws-btn-primary px-2.5 py-1 text-xs">
            <ImagePlus size={12} /> Add figures &amp; tables
          </button>
        </div>
      )}

      <ol className="grid grid-cols-1 gap-1 sm:grid-cols-2">
        {steps.map((step) => (
          <li key={step.id} className="flex items-start gap-2 rounded-md px-1.5 py-1" title={step.detail || ''}>
            <span className="mt-0.5 shrink-0"><StepIcon step={step} current={step.id === currentId} /></span>
            <span className="min-w-0">
              <span className={step.status === 'pending' && step.id !== currentId ? 'ws-muted' : 'ws-title'}>{step.label}</span>
              {step.detail && step.status !== 'pending' && (
                <span className="block truncate text-[10px] ws-muted">{step.detail}</span>
              )}
            </span>
          </li>
        ))}
      </ol>

      {recentLog.length > 0 && (
        <details className="text-[11px] ws-muted">
          <summary className="cursor-pointer">Activity</summary>
          <ul className="mt-1 space-y-0.5">
            {recentLog.map((entry) => (
              <li key={entry.at + entry.message}>{new Date(entry.at).toLocaleTimeString()} — {entry.message}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
