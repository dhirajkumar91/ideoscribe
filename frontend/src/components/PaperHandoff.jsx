import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FolderPlus, Loader2, Telescope } from 'lucide-react'
import { fetchLibraryPdf } from '../services/searchService'
import { handOffPapers } from '../utils/handoff'

const BUTTON =
  'inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 disabled:cursor-wait disabled:opacity-60'

// Buttons on a chat paper card that take the paper to the existing tools:
// "Find gaps" (the gap analyzer) and "Add to project". The library PDF is
// fetched once and handed over, so nothing has to be uploaded again.
export default function PaperHandoff({ paper, projects = [] }) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState('') // '' | 'gap' | 'project'
  const [error, setError] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)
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

  if (!paper?.document_id) return null

  async function handOff(kind, target, path) {
    if (busy) return
    setBusy(kind)
    setError('')
    setMenuOpen(false)
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    try {
      const file = await fetchLibraryPdf(paper, { signal: controller.signal })
      handOffPapers(target, [file])
      navigate(path)
    } catch (handoffError) {
      if (handoffError.name !== 'AbortError') setError(handoffError.message || "This paper's PDF could not be loaded.")
      setBusy('')
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => handOff('gap', 'gap', '/paper-gap-analyzer')}
        disabled={Boolean(busy)}
        title="Open this paper in the gap analyzer"
        className={BUTTON}
      >
        {busy === 'gap' ? <Loader2 size={13} className="animate-spin" /> : <Telescope size={13} />} Find gaps
      </button>
      <div ref={menuRef} className="relative">
        <button
          type="button"
          onClick={() => setMenuOpen((open) => !open)}
          disabled={Boolean(busy)}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          className={`${BUTTON} w-full`}
        >
          {busy === 'project' ? <Loader2 size={13} className="animate-spin" /> : <FolderPlus size={13} />} Add to project
        </button>
        {menuOpen && (
          <div role="menu" className="absolute right-0 z-20 mt-1 w-56 overflow-hidden rounded-xl border border-slate-200 bg-white py-1 text-sm shadow-lg">
            {projects.length ? (
              projects.slice(0, 12).map((project) => (
                <button
                  key={project.id}
                  type="button"
                  role="menuitem"
                  onClick={() => handOff('project', `project:${project.id}`, `/projects/${encodeURIComponent(project.id)}`)}
                  className="block w-full truncate px-3 py-2 text-left text-slate-700 hover:bg-slate-50 hover:text-slate-900"
                >
                  {project.name}
                </button>
              ))
            ) : (
              <p className="px-3 py-2 text-xs text-slate-500">No projects yet. Create one from the sidebar first.</p>
            )}
          </div>
        )}
      </div>
      {error && <p role="alert" className="max-w-[12rem] text-xs text-red-600">{error}</p>}
    </>
  )
}
