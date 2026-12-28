import { useEffect, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, FileDown, FileText, Loader2, Upload, X } from 'lucide-react'
import { analyzeAcrossPapers, analyzePaper, analyzeResearchGaps } from '../services/analysisService'
import { clearHandedOffPapers, handedOffPapers } from '../utils/handoff'

const DIMENSIONS = [
  ['architectural', 'Architecture'], ['algorithmic', 'Algorithms & models'],
  ['methodological', 'Methods'], ['dataset', 'Datasets'], ['evaluation', 'Evaluation'],
  ['scalability', 'Scalability'], ['security', 'Security & privacy'],
  ['explainability', 'Explainability & fairness'], ['application', 'Applications'],
  ['theoretical', 'Theory'], ['integration', 'Integration'], ['reproducibility', 'Reproducibility'],
]

function readableKey(key) {
  return key.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function ResultValue({ value, depth = 0 }) {
  if (value == null || value === '') return null
  if (Array.isArray(value)) {
    if (!value.length) return null
    if (value.every((item) => typeof item !== 'object' || item === null)) {
      return <ul className="mt-3 space-y-2">{value.map((item, index) => <li key={index} className="flex gap-3 text-[15px] leading-7 text-slate-700"><span className="mt-[11px] h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-500" /><span><ResultValue value={item} depth={depth + 1} /></span></li>)}</ul>
    }
    return <div className="mt-4 grid gap-3">{value.map((item, index) => <article key={index} className="break-inside-avoid rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><span className="mb-3 inline-flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-xs font-bold text-indigo-700">{String(index + 1).padStart(2, '0')}</span><ResultValue value={item} depth={depth + 1} /></article>)}</div>
  }
  if (typeof value === 'object') return <div className={depth > 0 ? 'space-y-4' : 'space-y-8'}>{Object.entries(value).map(([key, child]) => {
    if (child == null || child === '' || (Array.isArray(child) && child.length === 0)) return null
    const label = readableKey(key)
    const isConclusion = /conclusion|summary/i.test(key)
    return <section key={key} className={isConclusion ? 'break-inside-avoid rounded-xl border border-indigo-100 bg-indigo-50/60 p-5' : 'break-inside-avoid'}>
      {depth === 0
        ? <h2 className="mb-3 border-b border-slate-100 pb-2 text-xl font-semibold tracking-tight text-indigo-950">{label}</h2>
        : <h3 className="mb-1.5 text-sm font-semibold uppercase tracking-wide text-slate-500">{label}</h3>}
      <div className={depth === 0 ? 'text-[15px] leading-7 text-slate-700' : 'text-[15px] leading-7 text-slate-700'}><ResultValue value={child} depth={depth + 1} /></div>
    </section>
  })}</div>
  return <span className="whitespace-pre-wrap break-words">{String(value)}</span>
}

function FilePicker({ files, setFiles, multiple, maxFiles = 20 }) {
  const inputRef = useRef(null)
  function addFiles(selected) {
    const pdfs = Array.from(selected).filter((file) => file.name.toLowerCase().endsWith('.pdf'))
    setFiles((current) => [...current, ...pdfs.filter((file) => !current.some((item) => item.name === file.name && item.size === file.size))].slice(0, maxFiles))
  }
  return <div>
    <input ref={inputRef} type="file" accept="application/pdf,.pdf" multiple={multiple} className="sr-only" onChange={(event) => { addFiles(event.target.files || []); event.target.value = '' }} />
    <button type="button" onClick={() => inputRef.current?.click()} className="flex min-h-32 w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50 px-5 py-7 text-center transition hover:border-indigo-400 hover:bg-indigo-50/50">
      <Upload size={22} className="text-indigo-600" />
      <span className="mt-3 text-sm font-semibold text-slate-800">Choose {multiple ? 'PDF papers' : 'a PDF paper'}</span>
      <span className="mt-1 text-xs text-slate-500">PDF files only · up to 50 MB each{multiple ? ` · up to ${maxFiles} papers` : ''}</span>
    </button>
    {files.length > 0 && <ul className="mt-3 divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">{files.map((file, index) => <li key={`${file.name}-${file.size}`} className="flex items-center gap-3 px-3 py-2.5"><FileText size={17} className="shrink-0 text-indigo-600" /><span className="min-w-0 flex-1 truncate text-sm text-slate-700">{file.name}</span><span className="shrink-0 text-xs text-slate-400">{(file.size / 1024 / 1024).toFixed(1)} MB</span><button type="button" onClick={() => setFiles((current) => current.filter((_, itemIndex) => itemIndex !== index))} aria-label={`Remove ${file.name}`} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><X size={16} /></button></li>)}</ul>}
  </div>
}

export default function PaperAnalysisTool({ mode }) {
  const isPaper = mode === 'paper'
  const isGap = mode === 'gap'
  // PDFs handed over from the research chat ("Find gaps" on a paper card).
  const handoffTarget = isGap ? 'gap' : null
  const [files, setFiles] = useState(() => (handoffTarget ? handedOffPapers(handoffTarget) : []))
  useEffect(() => {
    if (handoffTarget) clearHandedOffPapers(handoffTarget)
  }, [handoffTarget])
  const [dimensions, setDimensions] = useState(DIMENSIONS.map(([id]) => id))
  const [minimumGapTarget, setMinimumGapTarget] = useState(4)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const title = isPaper ? 'Summarise a paper' : isGap ? 'Find gaps in a paper' : 'Compare papers'
  const description = isPaper
    ? 'Upload one research paper to extract its research question, methods, findings, limitations, and future directions.'
    : isGap
      ? 'Find evidence based research gaps from one paper or a collection, with control over the research dimensions.'
      : 'Compare two or more papers to surface shared themes, disagreements, limitations, and research opportunities.'
  const validFiles = files.filter((file) => file.name.toLowerCase().endsWith('.pdf') && file.size <= 50 * 1024 * 1024)
  const canRun = !loading && validFiles.length > 0 && (!isGap || dimensions.length > 0) && (isPaper || isGap || validFiles.length >= 2)

  async function submit(event) {
    event.preventDefault()
    if (!canRun) return
    setLoading(true); setError(''); setResult(null)
    try {
      const response = isPaper
        ? await analyzePaper(validFiles[0])
        : isGap
          ? await analyzeResearchGaps(validFiles, {
              gap_discovery: { enabled: true, dimensions, selection_mode: dimensions.length === DIMENSIONS.length ? 'all' : 'custom' },
              multi_dimensional_investigation: { enabled: true, strategy: 'automatic', combinations: [] },
              minimum_gap_target: Number(minimumGapTarget),
            })
          : await analyzeAcrossPapers(validFiles)
      setResult(response)
    } catch (requestError) {
      setError(requestError.message || 'The analysis could not be completed.')
    } finally { setLoading(false) }
  }

  return <div className="mx-auto max-w-5xl">
    <header className="mb-7 no-print"><p className="mb-2 text-sm font-semibold text-indigo-600">Research workspace</p><h1 className="text-3xl font-bold tracking-tight text-slate-900">{title}</h1><p className="mt-2 max-w-3xl text-slate-500">{description}</p></header>
    <form onSubmit={submit} className="analysis-form rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="mb-4 flex items-center justify-between gap-3"><div><h2 className="font-semibold text-slate-900">Source papers</h2><p className="mt-1 text-sm text-slate-500">{isPaper ? 'Select one PDF to analyze.' : isGap ? 'Select one or more PDFs (maximum 20).' : 'Select at least two different PDFs (maximum 20).'}</p></div></div>
      <FilePicker files={files} setFiles={setFiles} multiple={!isPaper} />
      {isGap && <div className="mt-6"><div className="flex flex-wrap items-end justify-between gap-3"><div><h2 className="font-semibold text-slate-900">Research dimensions</h2><p className="mt-1 text-sm text-slate-500">Choose which gap types to investigate.</p></div><label className="text-sm text-slate-600">Target gaps <select value={minimumGapTarget} onChange={(event) => setMinimumGapTarget(event.target.value)} className="ml-2 rounded-lg border border-slate-300 bg-white px-2 py-1.5"><option value={2}>2</option><option value={4}>4</option><option value={6}>6</option><option value={8}>8</option></select></label></div><div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{DIMENSIONS.map(([id, label]) => <label key={id} className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"><input type="checkbox" checked={dimensions.includes(id)} onChange={() => setDimensions((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id])} className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" />{label}</label>)}</div></div>}
      {error && <div role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700"><AlertCircle size={18} className="mt-0.5 shrink-0" />{error}</div>}
      <div className="mt-5 flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-slate-400">Uploads are sent securely to the configured analysis API.</p><button type="submit" disabled={!canRun} className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-300">{loading ? <><Loader2 size={17} className="animate-spin" />Analyzing…</> : <><FileText size={17} />Run {title}</>}</button></div>
    </form>
    {result && <section aria-live="polite" className="analysis-report mt-7 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-4 no-print"><div className="flex items-center gap-2"><CheckCircle2 size={19} className="text-emerald-600" /><h2 className="font-semibold text-slate-900">Analysis results</h2>{result.cached && <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">Cached</span>}</div><button type="button" onClick={() => window.print()} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"><FileDown size={17} />Export PDF</button></div><div className="report-content px-5 py-7 sm:px-9 sm:py-9"><div className="mb-8 border-b border-slate-200 pb-5"><p className="text-xs font-semibold uppercase tracking-[0.18em] text-indigo-600">Ideoscribe · Research report</p><h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-950">{title}</h1><p className="mt-2 text-sm text-slate-500">{files.map((file) => file.name).join(' · ')}</p>{result.report_id && <p className="mt-1 text-xs text-slate-400">Report ID: {result.report_id}</p>}</div><ResultValue value={result.report ?? result} /></div></section>}
  </div>
}
