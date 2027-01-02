import { useCallback, useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { deleteActivity, listActivity, updateActivity } from '../services/activityService'
import SidebarAccount from '../components/SidebarAccount'
import ShareDialog from '../components/ShareDialog'
import { GuestHeaderActions, GuestSidebarPrompt } from '../components/GuestPrompts'
import { useAuth } from '../auth/authContext'
import useDocumentTitle from '../hooks/useDocumentTitle'
import ThemeToggle from '../components/ThemeToggle'
import TokenUsageIndicator from '../components/TokenUsageIndicator'
import BrandMark, { BrandLockup, BRAND_INK } from '../components/BrandMark'
import ConfirmDialog from '../components/ConfirmDialog'
import ChatSearchDialog from '../components/ChatSearchDialog'
import useResizableSidebar, { useIsDesktop } from '../hooks/useResizableSidebar'
import {
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  WandSparkles,
  FileSearch,
  GitCompareArrows,
  Folder,
  History,
  Pin,
  PinOff,
  ChevronDown,
  ChevronRight,
  Plus,
  MoreHorizontal,
  Pencil,
  Share2,
  Search,
  ShieldCheck,
  SquarePen,
  Trash2,
  X as CloseIcon,
} from 'lucide-react'

const SIDEBAR_WIDTH_KEY = 'topicdoc-user-sidebar-width'
const LAST_EXPANDED_WIDTH_KEY = 'topicdoc-user-sidebar-last-expanded-width'
// Projects live in this browser, kept separately for each account.
const LEGACY_PROJECTS_KEY = 'topicdoc-workspace-projects'
const projectsKey = (userId) => `ideoscribe-projects:${userId}`
const RECENTS_PAGE_SIZE = 30

const TOOL_PAGES = [
  { to: '/paper-analysis', label: 'Summarise a paper', hint: 'Upload one PDF and get its key points, methods and results.', Icon: FileSearch },
  { to: '/paper-gap-analyzer', label: 'Find gaps in a paper', hint: 'Upload one PDF and see what it leaves unsolved.', Icon: WandSparkles },
  { to: '/cross-paper-analysis', label: 'Compare papers', hint: 'Upload several PDFs and compare them side by side.', Icon: GitCompareArrows },
]

function readProjects(userId) {
  if (!userId) return [] // guests have no projects
  try {
    let stored = window.localStorage.getItem(projectsKey(userId))
    if (stored === null) {
      // Projects saved before accounts existed go to the first account that
      // signs in here, and are removed from the shared key.
      stored = window.localStorage.getItem(LEGACY_PROJECTS_KEY)
      if (stored !== null) {
        window.localStorage.setItem(projectsKey(userId), stored)
        window.localStorage.removeItem(LEGACY_PROJECTS_KEY)
      }
    }
    const value = JSON.parse(stored || '[]')
    return Array.isArray(value) ? value.filter((project) => project?.id && project?.name) : []
  } catch {
    return []
  }
}

function createProjectId() {
  return window.crypto?.randomUUID?.() || `project-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export default function UserLayout() {
  const sidebar = useResizableSidebar(SIDEBAR_WIDTH_KEY, LAST_EXPANDED_WIDTH_KEY)
  const isDesktop = useIsDesktop()
  const [isMobileOpen, setIsMobileOpen] = useState(false)
  // Guests (signed out) can search, but nothing is saved: no Projects or Recents.
  const { user } = useAuth()
  const isGuest = !user
  const [projects, setProjects] = useState(() => readProjects(user?.id))
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [projectDialog, setProjectDialog] = useState(undefined)
  const [projectName, setProjectName] = useState('')
  const [projectDescription, setProjectDescription] = useState('')
  const [projectMenu, setProjectMenu] = useState(null)
  const location = useLocation()
  const navigate = useNavigate()

  // Icons only on the desktop rail; the mobile drawer is always expanded.
  const isCompact = sidebar.isRail && isDesktop
  const isProjectPage = location.pathname.startsWith('/projects/')
  const isWorkspacePage = isProjectPage || location.pathname.startsWith('/assistant')
  const isSearchPage = location.pathname === '/' || location.pathname.startsWith('/research/')

  // ---- Recents (saved research sessions) ----
  const [recents, setRecents] = useState([])
  const [recentsOpen, setRecentsOpen] = useState(true)
  const [recentsHasMore, setRecentsHasMore] = useState(false)
  const [recentsLoading, setRecentsLoading] = useState(Boolean(user))
  const [recentsError, setRecentsError] = useState(false)
  const [recentMenu, setRecentMenu] = useState(null)
  const [shareTarget, setShareTarget] = useState(null) // { id, title } of the chat being shared
  const [renamingId, setRenamingId] = useState(null)
  const [renameValue, setRenameValue] = useState('')
  // Reloads the first page, or appends the page starting at `offset`.
  // Passed to pages so a new search shows up straight away.
  const loadRecents = useCallback(async ({ offset = 0 } = {}) => {
    if (isGuest) return
    const append = offset > 0
    setRecentsLoading(true)
    setRecentsError(false)
    try {
      const page = await listActivity({ limit: RECENTS_PAGE_SIZE, offset })
      setRecents((items) => {
        if (!append) return page.items
        const known = new Set(items.map((item) => item.id))
        return [...items, ...page.items.filter((item) => !known.has(item.id))]
      })
      setRecentsHasMore(page.has_more)
    } catch {
      setRecentsError(true)
    } finally {
      setRecentsLoading(false)
    }
  }, [isGuest])

  // Initial load. State starts as "loading", so it only changes once the
  // request settles.
  useEffect(() => {
    if (isGuest) return undefined
    let cancelled = false
    listActivity({ limit: RECENTS_PAGE_SIZE })
      .then((page) => {
        if (cancelled) return
        setRecents(page.items)
        setRecentsHasMore(page.has_more)
      })
      .catch(() => {
        if (!cancelled) setRecentsError(true)
      })
      .finally(() => {
        if (!cancelled) setRecentsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [isGuest])

  // Browser tab title: the open chat, project or tool, like other AI apps.
  // A chat outside the loaded Recents page reports its own title (openChatTitle).
  const [openChatTitle, setOpenChatTitle] = useState(null)
  const chatId = location.pathname.match(/^\/research\/([^/]+)/)?.[1]
  const assistantConversationId = location.pathname.match(/^\/assistant\/([^/]+)/)?.[1]
  const projectId = location.pathname.match(/^\/projects\/([^/]+)/)?.[1]
  let pageTitle = TOOL_PAGES.find((page) => location.pathname.startsWith(page.to))?.label
  if (chatId) {
    pageTitle = recents.find((item) => item.id === chatId)?.title
      || (openChatTitle?.id === chatId ? openChatTitle.title : null)
  } else if (assistantConversationId) {
    pageTitle = openChatTitle?.id === assistantConversationId ? openChatTitle.title : 'Research Workspace'
  } else if (location.pathname.startsWith('/assistant')) {
    pageTitle = 'Research Workspace'
  } else if (projectId) {
    pageTitle = projects.find((project) => project.id === projectId)?.name
  } else if (location.pathname === '/') {
    pageTitle = 'New chat'
  }
  useDocumentTitle(pageTitle)

  // Close the options menu on any click outside it.
  useEffect(() => {
    if (!recentMenu) return undefined
    function handlePointerDown(event) {
      if (!event.target.closest?.('[data-recent-menu]')) setRecentMenu(null)
    }
    document.addEventListener('pointerdown', handlePointerDown)
    return () => document.removeEventListener('pointerdown', handlePointerDown)
  }, [recentMenu])

  const closeShareDialog = useCallback(() => setShareTarget(null), [])

  async function togglePinRecent(item) {
    setRecentMenu(null)
    try {
      await updateActivity(item.id, { pinned: !item.pinned })
      await loadRecents()
    } catch {
      window.alert('Could not update this session. Please try again.')
    }
  }

  function startRename(item) {
    setRecentMenu(null)
    setRenameValue(item.title)
    setRenamingId(item.id)
  }

  async function submitRename(item) {
    if (renamingId !== item.id) return
    setRenamingId(null)
    const title = renameValue.replace(/\s+/g, ' ').trim()
    if (!title || title === item.title) return
    setRecents((items) => items.map((entry) => entry.id === item.id ? { ...entry, title } : entry))
    try {
      // The server may add " (2)" etc. to keep titles unique; show what it saved.
      const saved = await updateActivity(item.id, { title })
      if (saved?.title && saved.title !== title) {
        setRecents((items) => items.map((entry) => entry.id === item.id ? { ...entry, title: saved.title } : entry))
      }
    } catch {
      setRecents((items) => items.map((entry) => entry.id === item.id ? { ...entry, title: item.title } : entry))
      window.alert('Could not rename this session. Please try again.')
    }
  }

  // Deletions ask first in an in-app dialog: { kind: 'recent' | 'project', item }.
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteError, setDeleteError] = useState('')

  function askToDelete(kind, item) {
    setRecentMenu(null)
    setProjectMenu(null)
    setDeleteError('')
    setPendingDelete({ kind, item })
  }

  const cancelDelete = useCallback(() => {
    setPendingDelete(null)
    setDeleteError('')
  }, [])

  async function confirmDelete() {
    if (!pendingDelete) return
    const { kind, item } = pendingDelete

    if (kind === 'project') {
      setProjects((items) => items.filter((entry) => entry.id !== item.id))
      if (location.pathname === `/projects/${item.id}`) navigate('/')
      setPendingDelete(null)
      return
    }

    setDeleteBusy(true)
    setDeleteError('')
    try {
      await deleteActivity(item.id)
      setRecents((items) => items.filter((entry) => entry.id !== item.id))
      if (location.pathname === `/research/${item.id}`) navigate('/')
      setPendingDelete(null)
    } catch {
      setDeleteError('Could not delete this chat. Please try again.')
    } finally {
      setDeleteBusy(false)
    }
  }

  useEffect(() => {
    if (!user) return
    try {
      window.localStorage.setItem(projectsKey(user.id), JSON.stringify(projects))
    } catch {
      // Project navigation remains available for the current session.
    }
  }, [projects, user])

  const [prevPathname, setPrevPathname] = useState(location.pathname)
  if (location.pathname !== prevPathname) {
    setPrevPathname(location.pathname)
    setIsMobileOpen(false)
  }

  useEffect(() => {
    if (!isMobileOpen) return undefined
    function handleKeyDown(event) {
      if (event.key === 'Escape') setIsMobileOpen(false)
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isMobileOpen])

  // Search previous chats (Ctrl/Cmd+Shift+K; plain Ctrl+K focuses the question box).
  const [searchOpen, setSearchOpen] = useState(false)
  useEffect(() => {
    if (isGuest) return undefined
    function handleKeyDown(event) {
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setIsMobileOpen(false)
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isGuest])

  // Rail shortcuts open the full sidebar on the section they stand for.
  function openSection(setOpen) {
    setOpen(true)
    sidebar.expand()
  }

  function openProjectDialog(project = null) {
    setProjectMenu(null)
    setProjectName(project?.name || '')
    setProjectDescription(project?.description || '')
    setProjectDialog(project)
  }

  // Adds a project to the sidebar and returns it; the caller opens it.
  function createProject(name, description = '') {
    const project = { id: createProjectId(), name, description, createdAt: new Date().toISOString() }
    setProjects((items) => [project, ...items])
    setProjectsOpen(true)
    return project
  }

  function saveProject(event) {
    event.preventDefault()
    const name = projectName.trim()
    if (!name) return
    if (projectDialog) {
      setProjects((items) => items.map((item) => item.id === projectDialog.id
        ? { ...item, name, description: projectDescription.trim() }
        : item))
    } else {
      const project = createProject(name, projectDescription.trim())
      navigate(`/projects/${project.id}`)
    }
    setProjectDialog(undefined)
  }


  return (
    <div className="relative flex h-screen h-dvh overflow-hidden bg-slate-50 text-slate-800">
      {isMobileOpen && (
        <button
          type="button"
          aria-label="Close navigation menu"
          onClick={() => setIsMobileOpen(false)}
          className="fixed inset-0 z-40 bg-slate-950/40 backdrop-blur-[1px] md:hidden"
        />
      )}

      <aside
        id="user-sidebar"
        aria-label="User navigation"
        style={{ '--sidebar-width': `${sidebar.width}px` }}
        className={`fixed inset-y-0 left-0 z-50 flex h-screen h-dvh shrink-0 w-72 flex-col overflow-hidden border-r border-slate-200 bg-slate-50 shadow-xl transition-[width,transform] duration-200 ease-out md:relative md:z-auto md:w-[var(--sidebar-width)] md:translate-x-0 md:shadow-none ${isMobileOpen ? 'translate-x-0' : '-translate-x-full'
          } ${sidebar.isResizing ? 'md:select-none md:transition-none' : ''}`}
      >
        {/* Pinned top section: brand header with the sidebar open/close control */}
        <div className={`flex h-14 shrink-0 items-center ${isCompact ? 'justify-center px-2' : 'gap-2 px-3'
          }`}>
          {isCompact ? (
            // Rail: the logo doubles as the "open sidebar" button; hovering swaps in the panel icon.
            <button
              type="button"
              onClick={sidebar.toggle}
              aria-label="Open sidebar"
              title="Open sidebar"
              aria-expanded={false}
              aria-controls="user-sidebar"
              className="group relative flex h-9 w-9 items-center justify-center rounded-xl focus-visible:outline-2 focus-visible:outline-indigo-500"
            >
              <span className="flex h-9 w-9 items-center justify-center transition-opacity group-hover:opacity-0 group-focus-visible:opacity-0">
                <BrandMark size={26} className={BRAND_INK} />
              </span>
              <span className="absolute inset-0 flex items-center justify-center rounded-xl text-slate-600 opacity-0 transition-opacity hover:bg-slate-100 group-hover:opacity-100 group-focus-visible:opacity-100">
                <PanelLeftOpen size={20} />
              </span>
            </button>
          ) : (
            <>
              <NavLink to="/" aria-label="Ideoscribe home" onClick={() => setIsMobileOpen(false)} className="flex min-w-0 items-center rounded-lg px-1 focus-visible:outline-2 focus-visible:outline-indigo-500">
                <BrandLockup />
              </NavLink>
              <button
                type="button"
                onClick={sidebar.toggle}
                aria-label="Close sidebar"
                title="Close sidebar"
                aria-expanded={true}
                aria-controls="user-sidebar"
                className="ml-auto hidden shrink-0 rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 md:inline-flex"
              >
                <PanelLeftClose size={20} />
              </button>
              <button
                type="button"
                onClick={() => setIsMobileOpen(false)}
                aria-label="Close navigation menu"
                className="ml-auto shrink-0 rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 md:hidden"
              >
                <PanelLeftClose size={20} />
              </button>
            </>
          )}
        </div>

        {/* Pinned: New chat stays in place while the navigation below scrolls */}
        <div className={`shrink-0 pt-3 pb-2 ${isCompact ? 'px-2' : 'px-3'}`}>
          {/* Always opens a fresh search page (a new location remounts it) */}
          <button
            type="button"
            onClick={() => {
              setIsMobileOpen(false)
              navigate('/')
            }}
            title={isCompact ? 'New chat' : undefined}
            aria-label="New chat"
            className={`flex min-h-11 w-full items-center rounded-lg text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 ${isCompact ? 'justify-center px-0' : 'gap-3 px-3'
              }`}
          >
            <SquarePen size={19} className="shrink-0" />
            {!isCompact && <span className="min-w-0 truncate">New chat</span>}
          </button>
          {!isGuest && (
            <button
              type="button"
              onClick={() => {
                setIsMobileOpen(false)
                setSearchOpen(true)
              }}
              title={isCompact ? 'Search chats (Ctrl+Shift+K)' : 'Ctrl+Shift+K'}
              aria-label="Search chats"
              aria-keyshortcuts="Control+Shift+K"
              className={`flex min-h-11 w-full items-center rounded-lg text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 ${isCompact ? 'justify-center px-0' : 'gap-3 px-3'
                }`}
            >
              <Search size={19} className="shrink-0" />
              {!isCompact && <span className="min-w-0 truncate">Search chats</span>}
            </button>
          )}
        </div>

        {/* Scrollable middle section: navigation (only this area scrolls) */}
        <nav className={`flex-1 min-h-0 overflow-x-hidden overflow-y-auto pt-2 pb-6 ${isCompact ? 'px-2' : 'px-3'}`}>
          {!isCompact && (
            <p className="mb-3 whitespace-nowrap px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Quick tools
            </p>
          )}
          {TOOL_PAGES.map(({ to, label, hint, Icon }) => (
            <NavLink
              key={to}
              to={to}
              title={isCompact ? `${label}: ${hint}` : hint}
              aria-label={label}
              onClick={() => setIsMobileOpen(false)}
              className={({ isActive }) =>
                `mt-1 flex min-h-11 items-center rounded-lg text-sm font-medium transition-colors ${isCompact ? 'justify-center px-0' : 'gap-3 px-3'
                } ${isActive ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`
              }
            >
              <Icon size={19} className="shrink-0" />
              {!isCompact && <span className="min-w-0 truncate">{label}</span>}
            </NavLink>
          ))}

          {user?.role === 'admin' && (
            <NavLink
              to="/admin"
              title={isCompact ? 'Admin workspace' : undefined}
              aria-label="Admin workspace"
              onClick={() => setIsMobileOpen(false)}
              className={`mt-1 flex min-h-11 items-center rounded-lg text-sm font-medium text-indigo-700 transition-colors hover:bg-indigo-50 ${
                isCompact ? 'justify-center px-0' : 'gap-3 px-3'
              }`}
            >
              <ShieldCheck size={19} className="shrink-0" />
              {!isCompact && <span className="min-w-0 truncate">Admin workspace</span>}
            </NavLink>
          )}

          {!isGuest && (<>
            <div className="mt-6 border-t border-slate-100 pt-4">
              {isCompact ? (
                <RailButton label="Projects" Icon={Folder} onClick={() => openSection(setProjectsOpen)} />
              ) : (
                <div className="flex items-center justify-between px-2">
                  <button type="button" onClick={() => setProjectsOpen((open) => !open)} aria-expanded={projectsOpen} className="flex min-h-9 items-center gap-2 rounded-lg pr-2 text-sm font-semibold text-slate-700 hover:bg-slate-100">
                    {projectsOpen ? <ChevronDown size={16} className="text-slate-400" /> : <ChevronRight size={16} className="text-slate-400" />}
                    <span>Research projects</span>
                  </button>
                  <button type="button" onClick={() => openProjectDialog()} title="Create project" aria-label="Create project" className="rounded-lg p-2 text-slate-500 opacity-70 transition hover:bg-indigo-50 hover:text-indigo-700 hover:opacity-100"><Plus size={17} /></button>
                </div>
              )}
              {projectsOpen && !isCompact && <div className="mt-1 space-y-1">
                {projects.map((project) => <div key={project.id} className={`group relative ${projectMenu === project.id ? 'z-30' : ''}`}>
                  <NavLink to={`/projects/${project.id}`} title={project.name} onClick={() => setIsMobileOpen(false)} className={({ isActive }) => `flex min-h-10 items-center gap-2 rounded-lg px-2 text-sm transition ${isActive ? 'bg-indigo-50 font-medium text-indigo-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`}>
                    <Folder size={16} className="shrink-0 text-slate-400 group-hover:text-indigo-500" />
                    <span className="min-w-0 flex-1 truncate pr-14">{project.name}</span>
                  </NavLink>
                  <div className={`absolute right-1 top-1/2 flex -translate-y-1/2 items-center gap-0.5 rounded-md bg-slate-100 pl-1 transition group-hover:opacity-100 group-focus-within:opacity-100 [@media(hover:none)]:opacity-100 ${projectMenu === project.id ? 'opacity-100' : 'opacity-0'}`}>
                    <button type="button" title="Create project" aria-label={`Create project from ${project.name}`} onClick={() => openProjectDialog()} className="rounded p-1.5 text-slate-400 hover:bg-indigo-50 hover:text-indigo-700"><Plus size={14} /></button>
                    <button type="button" title="Project options" aria-label={`Options for ${project.name}`} aria-expanded={projectMenu === project.id} onClick={() => setProjectMenu((current) => current === project.id ? null : project.id)} className="rounded p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><MoreHorizontal size={15} /></button>
                    {projectMenu === project.id && <div className="absolute right-0 top-full z-30 mt-1 w-36 rounded-xl border border-slate-200 bg-white p-1 shadow-xl">
                      <button type="button" onClick={() => openProjectDialog(project)} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-slate-50"><Pencil size={14} /> Rename</button>
                      <button type="button" onClick={() => askToDelete('project', project)} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-red-600 hover:bg-red-50"><Trash2 size={14} /> Delete</button>
                    </div>}
                  </div>
                </div>)}
                {!projects.length && <div className="px-3 py-2"><p className="text-xs leading-5 text-slate-500">A project guides you step by step from your papers to a finished research paper.</p><button type="button" onClick={() => openProjectDialog()} className="mt-2 inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"><Plus size={14} /> Start a research project</button></div>}
              </div>}
            </div>

            {/* Recents: saved research sessions. The rail shows a shortcut that opens the sidebar. */}
            {isCompact && (
              <div className="mt-1">
                <RailButton label="Recents" Icon={History} onClick={() => openSection(setRecentsOpen)} />
              </div>
            )}
            {!isCompact && (
              <div className="mt-4 border-t border-slate-100 pt-4">
                <button
                  type="button"
                  onClick={() => setRecentsOpen((open) => !open)}
                  aria-expanded={recentsOpen}
                  className="flex min-h-9 items-center gap-2 rounded-lg px-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
                >
                  {recentsOpen ? <ChevronDown size={16} className="text-slate-400" /> : <ChevronRight size={16} className="text-slate-400" />}
                  <span>Recents</span>
                </button>

                {recentsOpen && (
                  <div className="mt-1 space-y-0.5">
                    {recents.map((item) => {
                      const isRenaming = renamingId === item.id
                      const menuOpen = recentMenu === item.id
                      return (
                        <div key={item.id} className={`group relative ${menuOpen ? 'z-30' : ''}`}>
                          {isRenaming ? (
                            <form onSubmit={(event) => { event.preventDefault(); submitRename(item) }}>
                              <input
                                autoFocus
                                maxLength={200}
                                value={renameValue}
                                onChange={(event) => setRenameValue(event.target.value)}
                                onBlur={() => submitRename(item)}
                                onKeyDown={(event) => { if (event.key === 'Escape') setRenamingId(null) }}
                                aria-label="Session title"
                                className="w-full rounded-lg border border-indigo-300 bg-white px-2 py-2 text-sm text-slate-800 outline-none ring-4 ring-indigo-100"
                              />
                            </form>
                          ) : (
                            <NavLink
                              to={`/research/${item.id}`}
                              title={item.title}
                              onClick={() => setIsMobileOpen(false)}
                              className={({ isActive }) => `flex min-h-9 items-center gap-2 rounded-lg px-2 text-sm transition ${isActive ? 'bg-slate-100 font-medium text-slate-900' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                                }`}
                            >
                              {item.pinned && <Pin size={12} className="shrink-0 text-indigo-500" aria-label="Pinned" />}
                              <span className="min-w-0 flex-1 truncate pr-6">{item.title}</span>
                            </NavLink>
                          )}

                          {!isRenaming && (
                            <div data-recent-menu className="absolute right-1 top-1/2 -translate-y-1/2">
                              <button
                                type="button"
                                title="Options"
                                aria-label={`Options for ${item.title}`}
                                aria-expanded={menuOpen}
                                onClick={() => setRecentMenu(menuOpen ? null : item.id)}
                                className={`rounded-md p-1 text-slate-400 transition hover:bg-slate-200 hover:text-slate-700 group-hover:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100 ${menuOpen ? 'opacity-100' : 'opacity-0'}`}
                              >
                                <MoreHorizontal size={15} />
                              </button>
                              {menuOpen && (
                                <div className="absolute right-0 top-full z-30 mt-1 w-36 rounded-xl border border-slate-200 bg-white p-1 shadow-xl">
                                  <button type="button" onClick={() => togglePinRecent(item)} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-slate-50">
                                    {item.pinned ? <><PinOff size={14} /> Unpin</> : <><Pin size={14} /> Pin</>}
                                  </button>
                                  <button type="button" onClick={() => { setRecentMenu(null); setShareTarget({ id: item.id, title: item.title }) }} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-slate-50">
                                    <Share2 size={14} /> Share
                                  </button>
                                  <button type="button" onClick={() => startRename(item)} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-slate-700 hover:bg-slate-50">
                                    <Pencil size={14} /> Rename
                                  </button>
                                  <button type="button" onClick={() => askToDelete('recent', item)} className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-red-600 hover:bg-red-50">
                                    <Trash2 size={14} /> Delete
                                  </button>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )
                    })}

                    {recentsLoading && !recents.length && (
                      <div className="space-y-2 px-2 py-1" aria-label="Loading recents">
                        {[0, 1, 2].map((index) => <div key={index} className="h-3.5 animate-pulse rounded bg-slate-100" style={{ width: `${85 - index * 15}%` }} />)}
                      </div>
                    )}
                    {!recentsLoading && recentsError && (
                      <button type="button" onClick={() => loadRecents()} className="px-2 py-1.5 text-left text-xs text-slate-400 hover:text-indigo-600">
                        Couldn’t load recents. Retry
                      </button>
                    )}
                    {!recentsLoading && !recentsError && !recents.length && (
                      <p className="px-2 py-1.5 text-xs leading-5 text-slate-400">Your searches will appear here.</p>
                    )}
                    {recentsHasMore && (
                      <button
                        type="button"
                        disabled={recentsLoading}
                        onClick={() => loadRecents({ offset: recents.length })}
                        className="px-2 py-1.5 text-xs font-medium text-slate-500 hover:text-indigo-600 disabled:opacity-50"
                      >
                        {recentsLoading ? 'Loading…' : 'Show more'}
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </>)}
        </nav>

        {/* Pinned bottom section: the signed-in user (settings, appearance, sign out),
            or for guests an invitation to sign in so their research is saved */}
        <div className={`shrink-0 border-t border-slate-200 py-2.5 ${isCompact ? 'px-2' : 'px-3'}`}>
          {isGuest
            ? <GuestSidebarPrompt compact={isCompact} />
            : <SidebarAccount workspace="user" compact={isCompact} onNavigate={() => setIsMobileOpen(false)} />}
        </div>

        <div
          {...sidebar.resizeHandleProps}
          className="group absolute right-0 top-0 z-30 hidden h-full w-[6px] cursor-col-resize touch-none md:block"
        >
          <span className="absolute inset-y-0 right-0 w-[2px] bg-transparent transition-colors group-hover:bg-indigo-400 group-focus-visible:bg-indigo-500" />
        </div>
      </aside>

      <div className="flex h-screen h-dvh min-w-0 flex-1 flex-col overflow-hidden">
        {/* Borderless top row for non-workspace pages; ProjectWorkspace renders its own unified header */}
        {!isWorkspacePage && (
          <header className="flex h-14 shrink-0 items-center justify-between bg-transparent px-3 sm:px-5">
            <div className="flex min-w-0 items-center">
              <button
                type="button"
                onClick={() => setIsMobileOpen(true)}
                aria-label="Open navigation menu"
                aria-expanded={isMobileOpen}
                aria-controls="user-sidebar"
                className="rounded-lg p-2 text-slate-600 transition hover:bg-slate-100 md:hidden"
              >
                <Menu size={21} />
              </button>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <div className="flex shrink-0 items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-600">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span className="hidden sm:inline">Research Agent</span>
              </div>
              {!isGuest && <TokenUsageIndicator projectId={projectId || null} scope={projectId ? 'project' : 'general'} />}
              <ThemeToggle />
              {/* An open saved chat can be shared as a read-only link */}
              {!isGuest && chatId && (
                <button
                  type="button"
                  onClick={() => setShareTarget({ id: chatId, title: pageTitle })}
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
                >
                  <Share2 size={15} /> Share
                </button>
              )}
              {isGuest && <GuestHeaderActions />}
            </div>
          </header>
        )}

        {/* The search and project workspaces manage their own scroll area and docked composer. */}
        <main className={`relative min-h-0 min-w-0 flex-1 ${isSearchPage || isWorkspacePage ? 'overflow-clip' : 'overflow-y-auto overscroll-contain'} ${isSearchPage || isWorkspacePage ? 'p-0' : 'p-4 sm:p-6 lg:p-8'}`}>
          <Outlet context={{ projects, setProjects, createProject, refreshRecents: loadRecents, setOpenChatTitle, openMobileMenu: () => setIsMobileOpen(true) }} />
        </main>
      </div>
      {searchOpen && (
        <ChatSearchDialog
          recents={recents}
          onClose={() => setSearchOpen(false)}
          onOpenChat={(item) => {
            setSearchOpen(false)
            navigate(`/research/${item.id}`)
          }}
          onNewChat={() => {
            setSearchOpen(false)
            navigate('/')
          }}
        />
      )}
      {shareTarget && <ShareDialog sessionId={shareTarget.id} title={shareTarget.title} onClose={closeShareDialog} />}
      {projectDialog !== undefined && <ProjectDialog project={projectDialog} name={projectName} description={projectDescription} setName={setProjectName} setDescription={setProjectDescription} onClose={() => setProjectDialog(undefined)} onSubmit={saveProject} />}
      {pendingDelete && (
        <ConfirmDialog
          title={pendingDelete.kind === 'project' ? 'Delete project?' : 'Delete chat?'}
          message={
            pendingDelete.kind === 'project'
              ? <>The project <span className="font-medium text-slate-700">“{pendingDelete.item.name}”</span> will be permanently deleted. This can’t be undone.</>
              : <><span className="font-medium text-slate-700">“{pendingDelete.item.title}”</span> will be permanently deleted from your recents. This can’t be undone.</>
          }
          busy={deleteBusy}
          error={deleteError}
          onConfirm={confirmDelete}
          onCancel={cancelDelete}
        />
      )}
    </div>
  )
}

// One icon in the collapsed sidebar (rail), with its label as a tooltip.
function RailButton({ label, Icon, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label}
      aria-label={label}
      className="flex min-h-11 w-full items-center justify-center rounded-lg text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
    >
      <Icon size={19} className="shrink-0" />
    </button>
  )
}

function ProjectDialog({ project, name, description, setName, setDescription, onClose, onSubmit }) {
  return <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/40 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <form onSubmit={onSubmit} className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl">
      <div className="mb-5 flex items-start justify-between"><div><p className="text-xs font-semibold uppercase tracking-wide text-indigo-600">Workspace</p><h2 className="mt-1 text-xl font-semibold text-slate-900">{project ? 'Edit project' : 'New project'}</h2></div><button type="button" onClick={onClose} aria-label="Close dialog" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"><CloseIcon size={18} /></button></div>
      <label className="block text-sm font-medium text-slate-700">Project name<input autoFocus maxLength={80} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. AI in Healthcare" className="mt-1.5 w-full rounded-xl border border-slate-300 px-3 py-2.5 text-sm outline-none transition focus:border-indigo-400 focus:ring-4 focus:ring-indigo-100" /></label>
      <label className="mt-4 block text-sm font-medium text-slate-700">Description <span className="font-normal text-slate-400">(optional)</span><textarea maxLength={300} rows={3} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What are you researching?" className="mt-1.5 w-full resize-none rounded-xl border border-slate-300 px-3 py-2.5 text-sm outline-none transition focus:border-indigo-400 focus:ring-4 focus:ring-indigo-100" /></label>
      <div className="mt-5 flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100">Cancel</button><button type="submit" disabled={!name.trim()} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-300">{project ? 'Save changes' : 'Create project'}</button></div>
    </form>
  </div>
}
