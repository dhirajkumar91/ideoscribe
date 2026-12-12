import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  ChevronDown,
  ChevronUp,
  ImageOff,
  Maximize2,
  Quote,
  X,
} from 'lucide-react'
import { loadFigureImage } from '../services/figureService'

const TYPE_LABELS = {
  bar_chart: 'Bar chart',
  line_chart: 'Line chart',
  pie_chart: 'Pie chart',
  scatter_plot: 'Scatter plot',
  diagram_flowchart: 'Diagram',
  architecture: 'Architecture',
  equation: 'Equation',
  photo_or_medical_image: 'Image',
  other: 'Figure',
}

const TYPE_STYLES = {
  bar_chart: 'border-slate-200 bg-slate-50 text-slate-600',
  line_chart: 'border-slate-200 bg-slate-50 text-slate-600',
  pie_chart: 'border-slate-200 bg-slate-50 text-slate-600',
  scatter_plot: 'border-slate-200 bg-slate-50 text-slate-600',
  diagram_flowchart: 'border-slate-200 bg-slate-50 text-slate-600',
  architecture: 'border-slate-200 bg-slate-50 text-slate-600',
  equation: 'border-slate-200 bg-slate-50 text-slate-600',
  photo_or_medical_image: 'border-slate-200 bg-slate-50 text-slate-600',
  other: 'border-slate-200 bg-slate-50 text-slate-600',
}

function figureLabel(figure) {
  return figure.figure_number ? `Figure ${figure.figure_number}` : 'Figure'
}

// Captions repeat their own label ("Figure 3: ..."); the card already shows it.
function captionBody(figure) {
  const caption = String(figure.caption || '').trim()
  return caption.replace(/^\s*(fig(ure)?s?\.?|chart|diagram)\s*([0-9]+|[ivxlc]+)[a-z]?\s*[.:|\-–—]?\s*/i, '') || caption
}

// Object URL for a figure's image: { src, failed }; src is null while loading.
function useFigureImage(figure) {
  const [state, setState] = useState({ key: null, src: null, failed: false })
  const key = figure?.image_url || null

  useEffect(() => {
    if (!key) return undefined
    let cancelled = false
    loadFigureImage(figure)
      .then((src) => { if (!cancelled) setState({ key, src, failed: false }) })
      .catch(() => { if (!cancelled) setState({ key, src: null, failed: true }) })
    return () => { cancelled = true }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps -- the URL identifies the image

  if (!key) return { src: null, failed: true }
  return state.key === key ? state : { src: null, failed: false }
}

function FigureImage({ figure, onOpen }) {
  const { src, failed } = useFigureImage(figure)

  if (failed) {
    return (
      <div className="flex h-44 flex-col items-center justify-center gap-1.5 bg-slate-50 text-slate-400">
        <ImageOff size={20} />
        <span className="text-xs">Image unavailable</span>
      </div>
    )
  }

  if (!src) {
    return <div className="h-52 w-full animate-pulse bg-slate-50" aria-label="Loading figure" />
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      className="group/img relative block w-full bg-white"
      title="View full size"
    >
      <img
        src={src}
        alt={figure.caption || figureLabel(figure)}
        className="mx-auto h-52 w-full object-contain p-2"
      />
      <span className="absolute right-2 top-2 rounded-md bg-black/55 p-1 text-white opacity-0 transition group-hover/img:opacity-100">
        <Maximize2 size={13} />
      </span>
    </button>
  )
}

function FullSizeFigure({ figure }) {
  const { src, failed } = useFigureImage(figure)
  if (failed) return <p className="py-10 text-center text-sm text-slate-400">Image unavailable</p>
  if (!src) return <div className="mx-auto h-64 w-full animate-pulse rounded bg-slate-50" />
  return <img src={src} alt={figure.caption || figureLabel(figure)} className="mx-auto max-h-[70vh] w-auto max-w-full object-contain" />
}

// Numbers read off a chart are shown as approximations ("≈ 0.91"); labels
// such as series names are shown as they are.
function estimatedValue(value) {
  if (value === null || value === undefined) return ''
  const text = String(value).trim()
  return /^[-+]?(\d[\d,]*(\.\d+)?|\.\d+)%?$/.test(text) ? `≈ ${text}` : text
}

function FigureDataTable({ data }) {
  const columns = Array.isArray(data?.columns) ? data.columns : []
  const rows = Array.isArray(data?.rows) ? data.rows : []
  if (!rows.length) return null

  return (
    <div className="mt-2 overflow-hidden rounded-lg border border-slate-200">
      <p className="border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] font-medium text-slate-600">
        Values estimated from chart, not reported results
      </p>
      <div className="max-h-60 overflow-auto">
        <table className="min-w-full border-collapse text-xs">
          {columns.length > 0 && (
            <thead className="sticky top-0 bg-slate-100">
              <tr>
                {columns.map((column, index) => (
                  <th key={index} className="border-b border-slate-200 px-2.5 py-1.5 text-left font-semibold text-slate-700">
                    {String(column)}
                  </th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {rows.map((row, rowIndex) => (
              <tr key={rowIndex} className={rowIndex % 2 ? 'bg-slate-50/70' : 'bg-white'}>
                {(Array.isArray(row) ? row : [row]).map((value, index) => (
                  <td key={index} className="border-b border-slate-100 px-2.5 py-1.5 tabular-nums text-slate-700">
                    {estimatedValue(value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function FigureCard({ figure, onOpen }) {
  const [showDetails, setShowDetails] = useState(false)
  const type = TYPE_LABELS[figure.figure_type] ? figure.figure_type : 'other'
  const caption = captionBody(figure)
  const references = Array.isArray(figure.referenced_by) ? figure.referenced_by : []
  const hasData = Array.isArray(figure.data_json?.rows) && figure.data_json.rows.length > 0
  const hasDetails = Boolean(figure.description || references.length || hasData || figure.latex)

  return (
    <figure className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-100">
        <FigureImage figure={figure} onOpen={onOpen} />
      </div>
      <figcaption className="flex flex-1 flex-col gap-2 p-3.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs font-semibold text-slate-800">{figureLabel(figure)}</span>
          <span className={`rounded-md border px-1.5 py-0.5 text-[10px] font-semibold ${TYPE_STYLES[type]}`}>
            {TYPE_LABELS[type]}
          </span>
          {figure.page_number ? (
            <span className="text-[11px] tabular-nums text-slate-400">p. {figure.page_number}</span>
          ) : null}
          {figure.matched_by === 'cited_in_passage' && (
            <span
              className="ml-auto inline-flex items-center gap-1 text-[10px] font-medium text-slate-500"
              title="A matching passage refers to this figure"
            >
              <Quote size={10} /> Cited in passage
            </span>
          )}
        </div>

        {caption ? (
          <p className={`text-[13px] leading-relaxed text-slate-600 ${showDetails ? '' : 'line-clamp-3'}`}>
            {caption}
          </p>
        ) : (
          <p className="text-[13px] italic text-slate-400">No caption found in the paper.</p>
        )}

        {showDetails && (
          <div className="space-y-2">
            {figure.description && (
              <p className="text-[13px] leading-relaxed text-slate-700">{figure.description}</p>
            )}
            {references.length > 0 && (
              <div className="rounded-lg bg-slate-50 px-3 py-2">
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Mentioned in text</p>
                <ul className="space-y-1">
                  {references.map((sentence, index) => (
                    <li key={index} className="text-xs leading-relaxed text-slate-600">“{sentence}”</li>
                  ))}
                </ul>
              </div>
            )}
            {figure.latex && (
              <pre className="overflow-x-auto rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700">{figure.latex}</pre>
            )}
            {hasData && <FigureDataTable data={figure.data_json} />}
          </div>
        )}

        {(hasDetails || caption.length > 180) && (
          <button
            type="button"
            onClick={() => setShowDetails((previous) => !previous)}
            className="mt-auto inline-flex items-center gap-1 self-start text-xs font-medium text-slate-500 hover:text-slate-900"
          >
            {showDetails
              ? <><ChevronUp size={13} /> Less</>
              : <><ChevronDown size={13} /> {hasData ? 'Details & data' : 'Details'}</>}
          </button>
        )}
      </figcaption>
    </figure>
  )
}

function FigureLightbox({ figure, onClose }) {
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    // Keep the page behind still while the viewer is open.
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = previousOverflow
    }
  }, [onClose])

  // Rendered on <body>: inside the result card, the card's hover transform
  // and overflow-hidden trapped this "fixed" overlay inside the card.
  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label={figureLabel(figure)}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-2.5">
          <p className="text-sm font-semibold text-slate-800">
            {figureLabel(figure)}
            {figure.page_number ? <span className="ml-2 font-normal text-slate-400">p. {figure.page_number}</span> : null}
          </p>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            aria-label="Close"
          >
            <X size={16} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-auto bg-white p-4">
          <FullSizeFigure figure={figure} />
        </div>
        {figure.caption && (
          <p className="border-t border-slate-100 px-4 py-3 text-sm leading-relaxed text-slate-600">{figure.caption}</p>
        )}
      </div>
    </div>,
    document.body,
  )
}

export default function DocumentFiguresBlock({ figures }) {
  const list = Array.isArray(figures) ? figures : []
  const [open, setOpen] = useState(null)

  if (list.length === 0) {
    return <p className="text-sm italic text-slate-500">No relevant figures found for this document.</p>
  }

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        {list.map((figure) => (
          <FigureCard key={figure.figure_id} figure={figure} onOpen={() => setOpen(figure)} />
        ))}
      </div>
      {open && <FigureLightbox figure={open} onClose={() => setOpen(null)} />}
    </>
  )
}
