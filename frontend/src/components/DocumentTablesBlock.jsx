import { useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'

const PREVIEW_ROWS = 6
const NUMERIC = /^[-+±]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:%|[eE][-+]?\d+)?$/

function cellText(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') {
    return Object.values(value).filter((v) => v !== null && v !== '').join('; ')
  }
  return String(value).replace(/[\u200b-\u200d\u2060\ufeff]/g, '').trim()
}

function isNumeric(value) {
  const text = cellText(value).replace(/\s+/g, '').replace(/[.,;:]+$/, '')
  return text !== '' && NUMERIC.test(text)
}

function isBlank(value) {
  const text = cellText(value)
  return text === '' || text === '—' || text === '-' || text === '*'
}

// Tables saved in older chats were not normalized by the server: recognise a
// header stored as the first row, and pad ragged rows so cells line up.
function normalizeLegacy(table) {
  let rows = (Array.isArray(table.table_data) ? table.table_data : [])
    .map((row) => (Array.isArray(row) ? row : row && typeof row === 'object' ? Object.values(row) : [row]))
    .map((row) => row.map(cellText))
    .filter((row) => row.some((cell) => !isBlank(cell)))

  let columns = Array.isArray(table.column_headers) ? table.column_headers.map(cellText) : []
  if (!columns.some(Boolean)) {
    columns = []
    const first = rows[0] || []
    const filled = first.filter((cell) => !isBlank(cell))
    const looksLikeHeader =
      rows.length > 1 &&
      filled.length >= 2 &&
      first.length - filled.length <= 1 &&
      filled.every((cell) => cell.length <= 80 && !isNumeric(cell))
    if (looksLikeHeader) {
      columns = first
      rows = rows.slice(1)
    }
  }

  const width = Math.max(columns.length, ...rows.map((row) => row.length), 0)
  const pad = (row) => Array.from({ length: width }, (_, index) => row[index] ?? '')
  return { columns: columns.length ? pad(columns) : [], rows: rows.map(pad) }
}

function tableGrid(table) {
  // Current API responses are already normalized (see backend
  // search/table_display.py) and carry numeric_columns.
  const grid = Array.isArray(table.numeric_columns)
    ? {
        columns: Array.isArray(table.column_headers) ? table.column_headers.map(cellText) : [],
        rows: (Array.isArray(table.table_data) ? table.table_data : []).map((row) =>
          (Array.isArray(row) ? row : []).map(cellText),
        ),
      }
    : normalizeLegacy(table)

  const width = Math.max(grid.columns.length, ...grid.rows.map((row) => row.length), 0)
  const numeric = Array.isArray(table.numeric_columns) && table.numeric_columns.length === width
    ? table.numeric_columns
    : Array.from({ length: width }, (_, index) => {
        const values = grid.rows.map((row) => row[index]).filter((value) => !isBlank(value))
        return values.length > 0 && values.filter(isNumeric).length / values.length >= 0.6
      })
  return { ...grid, width, numeric }
}

function tableHeading(table) {
  const title = cellText(table.table_title)
  if (table.table_number && title && !/^table\s*\d/i.test(title)) {
    return `Table ${table.table_number}. ${title}`
  }
  if (title) return title
  return table.table_number ? `Table ${table.table_number}` : 'Untitled table'
}

function TableCard({ table, compactByDefault }) {
  const { columns, rows, width, numeric } = tableGrid(table)
  const [expanded, setExpanded] = useState(!compactByDefault)
  const canCollapse = rows.length > PREVIEW_ROWS
  const visible = expanded || !canCollapse ? rows : rows.slice(0, PREVIEW_ROWS)
  const heading = tableHeading(table)

  if (width === 0 || rows.length === 0) return null

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-start justify-between gap-3 border-b border-slate-100 bg-slate-50 px-4 py-2.5">
        <p className="line-clamp-2 min-w-0 text-sm font-semibold leading-snug text-slate-800" title={heading}>
          {heading}
        </p>
        {table.page_start ? (
          <span className="shrink-0 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-slate-500">
            p. {table.page_start}
          </span>
        ) : null}
      </div>

      <div className={`overflow-auto ${expanded && canCollapse ? 'max-h-[28rem]' : ''}`}>
        <table className="min-w-full border-collapse text-[13px] leading-snug">
          {columns.length > 0 && (
            <thead className="sticky top-0 z-10">
              <tr className="bg-slate-100">
                {columns.map((label, index) => (
                  <th
                    key={index}
                    scope="col"
                    className={[
                      'border-b border-r border-slate-200 px-3 py-2 align-bottom text-xs font-semibold text-slate-700 last:border-r-0',
                      'min-w-[6rem] max-w-[20rem] break-words',
                      numeric[index] ? 'text-right' : 'text-left',
                    ].join(' ')}
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {visible.map((row, rowIndex) => (
              <tr key={rowIndex} className={rowIndex % 2 === 0 ? 'bg-white' : 'bg-slate-50/70'}>
                {Array.from({ length: width }, (_, index) => {
                  const value = row[index] ?? ''
                  return (
                    <td
                      key={index}
                      className={[
                        'border-b border-r border-slate-100 px-3 py-2 align-top text-slate-700 last:border-r-0',
                        'min-w-[6rem] max-w-[20rem] whitespace-normal break-words',
                        numeric[index] ? 'text-right tabular-nums' : 'text-left',
                        index === 0 ? 'font-medium text-slate-800' : '',
                      ].join(' ')}
                    >
                      {isBlank(value) ? '' : value}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {canCollapse && (
        <button
          type="button"
          onClick={() => setExpanded((previous) => !previous)}
          className="flex w-full items-center justify-center gap-1 border-t border-slate-100 bg-slate-50 px-4 py-2 text-xs font-medium text-indigo-600 transition hover:bg-indigo-50 hover:text-indigo-800"
        >
          {expanded
            ? <><ChevronUp size={14} /> Show fewer rows</>
            : <><ChevronDown size={14} /> Show all {rows.length} rows</>}
        </button>
      )}
    </div>
  )
}

export default function DocumentTablesBlock({ tables, compactByDefault = false }) {
  const list = Array.isArray(tables) ? tables : []
  if (list.length === 0) {
    return <p className="text-sm italic text-slate-500">No tables found for this document.</p>
  }
  return (
    <div className="space-y-5">
      {list.map((table, index) => (
        <TableCard key={table.table_id || index} table={table} compactByDefault={compactByDefault} />
      ))}
    </div>
  )
}
