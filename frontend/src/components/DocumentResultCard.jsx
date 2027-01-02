import { useState } from 'react'
import {
  FileText,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Quote,
  Table2,
  Image as ImageIcon,
  Loader2,
} from 'lucide-react'
import DocumentSummaryBlock from './DocumentSummaryBlock'
import DocumentTablesBlock from './DocumentTablesBlock'
import DocumentFiguresBlock from './DocumentFiguresBlock'
import { highlightText } from '../utils/highlight'

const MAX_AUTHORS = 4

function formatPublished(value) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return { year: String(value), full: String(value) }
  return { year: String(date.getFullYear()), full: date.toLocaleDateString() }
}

function getPassagePages(passages) {
  const pages = passages
    .map((passage) => Number(passage?.page_number ?? passage?.page_start))
    .filter((page) => Number.isFinite(page) && page > 0)
  return [...new Set(pages)].sort((a, b) => a - b)
}

export default function DocumentResultCard({
  paper,
  tables,
  summaryLoading = false,
  rank,
  relevance,
  terms = [],
  actions = null,
  // With onToggleSelect, a checkbox picks this paper for a project.
  selected = false,
  onToggleSelect = null,
}) {
  const [expanded, setExpanded] = useState(false)
  const authors = Array.isArray(paper.authors) ? paper.authors.filter(a => a && String(a).trim() && String(a).trim() !== ',') : []
  const docTables = Array.isArray(paper.relevant_tables) && paper.relevant_tables.length
    ? paper.relevant_tables
    : (tables || []).filter(t => t.document_id === paper.document_id)
  const docFigures = Array.isArray(paper.relevant_figures) ? paper.relevant_figures : []
  const passages = Array.isArray(paper.relevant_passages) ? paper.relevant_passages : []
  const firstPassage = passages[0] || null
  const passageText = firstPassage
    ? (Array.isArray(firstPassage.blocks) && firstPassage.blocks[0]?.text) || firstPassage.content || ''
    : ''
  // The abstract reads as a complete description; the first passage block is
  // often a sentence fragment, so it is only the fallback.
  const abstractText = typeof paper.abstract === 'string' ? paper.abstract.trim() : ''
  const snippetText = abstractText || passageText

  const dateInfo = formatPublished(paper.published_date)
  const shownAuthors = authors.slice(0, MAX_AUTHORS)
  const hiddenAuthorCount = authors.length - shownAuthors.length
  const passagePages = getPassagePages(passages)
  const relevancePercent = Number.isFinite(relevance)
    ? Math.max(6, Math.round(Math.min(1, Math.max(0, relevance)) * 100))
    : null

  return (
    <article className={`group overflow-hidden rounded-2xl border bg-white transition duration-200 hover:shadow-[0_12px_32px_-16px_rgba(15,23,42,0.25)] ${selected ? 'border-indigo-300 ring-1 ring-indigo-200' : expanded ? 'border-slate-300 shadow-md' : 'border-slate-200 shadow-sm hover:-translate-y-0.5 hover:border-slate-300'}`}>
      <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-start sm:p-6">
        <div className="hidden shrink-0 flex-col items-center gap-2 sm:flex">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-500 transition group-hover:bg-slate-200">
            <FileText size={18} />
          </div>
          {rank && <span className="text-[11px] font-semibold tabular-nums text-slate-400">#{rank}</span>}
        </div>
        <div className="min-w-0 flex-1">
          <div className="mb-2 flex flex-wrap items-center gap-1.5">
            {onToggleSelect && (
              <label className="mr-1 inline-flex cursor-pointer items-center gap-1.5 rounded-md py-0.5 pr-1 text-[11px] font-semibold text-slate-500 hover:text-slate-800">
                <input
                  type="checkbox"
                  checked={selected}
                  onChange={onToggleSelect}
                  aria-label={`Select “${paper.title || 'Untitled Document'}” for a project`}
                  className="h-4 w-4 cursor-pointer rounded border-slate-300 accent-indigo-600"
                />
                <span aria-hidden="true" className={selected ? 'text-indigo-700' : undefined}>{selected ? 'Selected' : 'Select'}</span>
              </label>
            )}
            {rank === 1 && (
              <span className="rounded-md bg-slate-900 px-2 py-0.5 text-[11px] font-semibold text-slate-50">
                Top match
              </span>
            )}
            {paper.source_name && (
              <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                {paper.source_name}
              </span>
            )}
            {dateInfo && (
              <span title={dateInfo.full} className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-slate-600">
                {dateInfo.year}
              </span>
            )}
            {/* Only in-progress work is worth a status; a finished summary
                is simply there when the card is expanded. */}
            {summaryLoading && (
              <span className="ml-auto inline-flex items-center gap-1 text-[11px] font-medium text-slate-400">
                <Loader2 size={12} className="animate-spin" /> Summarizing…
              </span>
            )}
          </div>
          <h3 className="text-[17px] font-semibold leading-snug text-slate-900">
            {highlightText(paper.title || 'Untitled Document', terms)}
          </h3>
          <p className="mt-1.5 text-sm text-slate-500" title={authors.length > MAX_AUTHORS ? authors.join(', ') : undefined}>
            {authors.length ? (
              <>
                <span className="font-medium text-slate-700">{shownAuthors.join(', ')}</span>
                {hiddenAuthorCount > 0 && <span className="text-slate-400"> +{hiddenAuthorCount} more</span>}
              </>
            ) : (
              <span className="italic text-slate-400">Authors not listed</span>
            )}
          </p>
          {snippetText && (
            <p className="mt-3 line-clamp-3 text-sm leading-7 text-slate-600">{highlightText(snippetText, terms)}</p>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
            {relevancePercent !== null && (
              <div
                className="flex items-center gap-2"
                title={`Relevance score ${Number(paper.document_relevance_score).toFixed(2)}, shown relative to the top result`}
              >
                <span className="text-[11px] font-medium text-slate-400">Relevance</span>
                <span className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-100">
                  <span
                    className="block h-full rounded-full bg-slate-900"
                    style={{ width: `${relevancePercent}%` }}
                  />
                </span>
              </div>
            )}
            {passages.length > 0 && (
              <span
                title="Matching passages found in this document"
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600"
              >
                <Quote size={12} />
                {passages.length} matching passage{passages.length !== 1 ? 's' : ''}
                {passagePages.length > 0 && <span className="text-slate-400">· p. {passagePages.join(', ')}</span>}
              </span>
            )}
            {docTables.length > 0 && (
              <button
                type="button"
                onClick={() => setExpanded(true)}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900"
              >
                <Table2 size={12} />
                {docTables.length} table{docTables.length !== 1 ? 's' : ''}
              </button>
            )}
            {docFigures.length > 0 && (
              <button
                type="button"
                onClick={() => setExpanded(true)}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900"
              >
                <ImageIcon size={12} />
                {docFigures.length} figure{docFigures.length !== 1 ? 's' : ''}
              </button>
            )}
          </div>
        </div>
        <div className="flex shrink-0 flex-row flex-wrap items-center gap-2 sm:flex-col sm:flex-nowrap sm:items-stretch">
          {paper.pdf_url && (
            <a href={paper.pdf_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900">
              <ExternalLink size={13} /> Open PDF
            </a>
          )}
          {paper.source_url && !paper.pdf_url && (
            <a href={paper.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900">
              <ExternalLink size={13} /> View Source
            </a>
          )}
          <button
            type="button"
            onClick={() => setExpanded(!expanded)}
            aria-expanded={expanded}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900"
          >
            {expanded ? <><ChevronUp size={14} /> Collapse</> : <><ChevronDown size={14} /> Expand</>}
          </button>
          {actions}
        </div>
      </div>
      {expanded && (
        <div className="space-y-5 border-t border-slate-100 bg-slate-50/40 p-5 sm:p-6">
          <div>
            <h4 className="text-sm font-semibold text-slate-800 mb-2">Summary</h4>
            <DocumentSummaryBlock summary={paper.summary} loading={summaryLoading} pdfUrl={paper.pdf_url} />
          </div>
          <div>
            <h4 className="text-sm font-semibold text-slate-800 mb-2">Tables</h4>
            <DocumentTablesBlock tables={docTables} compactByDefault />
          </div>
          {docFigures.length > 0 && (
            <div>
              <h4 className="text-sm font-semibold text-slate-800 mb-2">Figures</h4>
              <DocumentFiguresBlock figures={docFigures} />
            </div>
          )}
        </div>
      )}
    </article>
  )
}
