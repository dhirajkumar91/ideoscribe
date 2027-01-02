import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronDown, ChevronUp, FolderPlus, Loader2, Plus, X } from 'lucide-react'
import { fetchLibraryPdf } from '../services/searchService'
import { handOffPapers, loadPaperPdfs } from '../utils/handoff'

const SECONDARY =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-60'
const PRIMARY =
  'inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-300'

const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`

// The bar above the composer while papers are picked in the chat: it takes
// them, as PDFs, to a new or existing research project, whose steps then
// turn them into a new paper.
export default function PaperSelectionBar({ papers, projects = [], createProject, suggestedName = '', onRemove, onClear }) {
  const navigate = useNavigate()
  const [listOpen, setListOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // Some PDFs failed: what loaded, where it was going, and what failed.
  const [partial, setPartial] = useState(null)
  const menuRef = useRef(null)
  const controllerRef = useRef(null)

  useEffect(() => () => controllerRef.current?.abort(), [])

  useEffect(() => {
    if (!menuOpen) return undefined
    const close = (event) => {
      if (event.type === 'keydown' ? event.key === 'Escape' : !menuRef.current?.contains(event.target)) setMenuOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [menuOpen])

  // A changed pick makes an earlier "some failed" notice out of date.
  const pickKey = papers.map((paper) => paper.document_id).join('|')
  const [shownPick, setShownPick] = useState(pickKey)
  if (shownPick !== pickKey) {
    setShownPick(pickKey)
    setPartial(null)
    setError('')
  }

  if (!papers.length) return null

  // destination: { project } for an existing one, or { name } for a new one.
  function open(destination, files) {
    const project = destination.project || createProject(destination.name)
    handOffPapers(`project:${project.id}`, files)
    onClear()
    navigate(`/projects/${encodeURIComponent(project.id)}`)
  }

  async function send(destination) {
    if (busy) return
    setMenuOpen(false)
    setError('')
    setPartial(null)
    setBusy(true)
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    try {
      const { files, failed } = await loadPaperPdfs(papers, fetchLibraryPdf, { signal: controller.signal })
      if (!files.length) {
        setError(failed.length === 1 ? failed[0].error : 'None of the selected papers\' PDFs could be loaded. Try again.')
      } else if (failed.length) {
        setPartial({ destination, files, failed })
      } else {
        open(destination, files)
        return
      }
    } catch (loadError) {
      if (loadError.name === 'AbortError') return
      setError(loadError.message || 'The PDFs could not be loaded. Try again.')
    }
    setBusy(false)
  }

  function startProject(event) {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return
    setNaming(false)
    send({ name: trimmed })
  }

  const destinationName = (destination) => destination.project?.name || destination.name

  return (
    <div className="mb-2 rounded-2xl border border-indigo-200 bg-indigo-50/70 px-3 py-2.5 sm:px-4" role="region" aria-label="Selected papers">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setListOpen((value) => !value)}
          aria-expanded={listOpen}
          className="inline-flex items-center gap-1 text-sm font-semibold text-indigo-800 hover:text-indigo-950"
        >
          {plural(papers.length, 'paper')} selected
          {listOpen ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
        </button>
        <button type="button" onClick={onClear} disabled={busy} className="text-xs font-medium text-indigo-700 underline-offset-2 hover:underline disabled:opacity-60">
          Clear
        </button>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          {busy && (
            <span role="status" className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-800">
              <Loader2 size={13} className="animate-spin" /> Loading {plural(papers.length, 'PDF')}…
            </span>
          )}
          <div ref={menuRef} className="relative">
            <button
              type="button"
              onClick={() => setMenuOpen((value) => !value)}
              disabled={busy}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              className={SECONDARY}
            >
              <FolderPlus size={13} /> Add to project <ChevronDown size={13} />
            </button>
            {menuOpen && (
              <div role="menu" className="absolute bottom-full right-0 z-30 mb-1 max-h-72 w-60 overflow-y-auto rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg">
                {projects.length ? (
                  projects.map((project) => (
                    <button
                      key={project.id}
                      type="button"
                      role="menuitem"
                      onClick={() => send({ project })}
                      className="block w-full truncate px-3 py-2 text-left text-slate-700 hover:bg-slate-50 hover:text-slate-900"
                    >
                      {project.name}
                    </button>
                  ))
                ) : (
                  <p className="px-3 py-2 text-xs text-slate-500">No projects yet. Start one with the button beside this.</p>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => { setName(suggestedName); setNaming(true) }}
            disabled={busy}
            className={PRIMARY}
          >
            <Plus size={14} /> Start a research project
          </button>
        </div>
      </div>

      {naming && (
        <form onSubmit={startProject} className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-indigo-100 pt-2.5">
          <label htmlFor="selection-project-name" className="text-xs font-medium text-slate-600">Project name</label>
          <input
            id="selection-project-name"
            autoFocus
            value={name}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Escape') setNaming(false) }}
            maxLength={120}
            placeholder="e.g. Dysarthria detection with ML"
            className="min-w-[14rem] flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 outline-none focus:border-indigo-400 focus:ring-2 focus:ring-indigo-100"
          />
          <button type="submit" disabled={!name.trim()} className={PRIMARY}>
            Create with {plural(papers.length, 'paper')}
          </button>
          <button type="button" onClick={() => setNaming(false)} className={SECONDARY}>Cancel</button>
        </form>
      )}

      {listOpen && (
        <ul className="mt-2.5 max-h-44 space-y-1 overflow-y-auto border-t border-indigo-100 pt-2.5">
          {papers.map((paper) => (
            <li key={paper.document_id} className="flex items-center gap-2 text-xs text-slate-700">
              <span className="min-w-0 flex-1 truncate" title={paper.title}>{paper.title || 'Untitled Document'}</span>
              <button
                type="button"
                onClick={() => onRemove(paper)}
                disabled={busy}
                aria-label={`Remove “${paper.title || 'Untitled Document'}” from the selection`}
                className="rounded p-0.5 text-slate-400 hover:bg-white hover:text-slate-700 disabled:opacity-60"
              >
                <X size={13} />
              </button>
            </li>
          ))}
        </ul>
      )}

      {error && <p role="alert" className="mt-2 text-xs text-red-600">{error}</p>}

      {partial && (
        <div role="alert" className="mt-2.5 rounded-xl border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
          <p className="font-medium">
            {partial.failed.length === 1 ? 'This PDF' : `These ${partial.failed.length} PDFs`} could not be loaded:
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {partial.failed.map(({ paper, error: reason }) => (
              <li key={paper.document_id}><span className="font-medium">{paper.title || 'Untitled Document'}</span>: {reason}</li>
            ))}
          </ul>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" onClick={() => open(partial.destination, partial.files)} className={PRIMARY}>
              Continue to “{destinationName(partial.destination)}” with {plural(partial.files.length, 'paper')}
            </button>
            <button type="button" onClick={() => setPartial(null)} className={SECONDARY}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  )
}
