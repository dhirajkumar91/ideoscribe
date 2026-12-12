import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  BookOpen,
  Search,
  Files,
  Settings,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
} from 'lucide-react'
import BrandMark, { BrandLockup, BRAND_INK } from '../components/BrandMark'
import ThemeToggle from '../components/ThemeToggle'
import useDocumentTitle from '../hooks/useDocumentTitle'
import useResizableSidebar, { useIsDesktop } from '../hooks/useResizableSidebar'

const SIDEBAR_WIDTH_KEY = 'topicdoc-admin-sidebar-width'
const LAST_EXPANDED_WIDTH_KEY = 'topicdoc-admin-sidebar-last-expanded-width'
const navigationItems = [
  { to: '/admin/documents', label: 'Documents', icon: Files },
  { to: '/admin/discovery', label: 'Research Discovery', icon: Search },
]

export default function AdminLayout() {
  const sidebar = useResizableSidebar(SIDEBAR_WIDTH_KEY, LAST_EXPANDED_WIDTH_KEY)
  const isDesktop = useIsDesktop()
  const [isMobileOpen, setIsMobileOpen] = useState(false)
  const location = useLocation()
  useDocumentTitle(navigationItems.find((item) => location.pathname.startsWith(item.to))?.label || 'Admin')

  // Icons only on the desktop rail; the mobile drawer is always expanded.
  const isCompact = sidebar.isRail && isDesktop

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

  const navLinkClass = ({ isActive }) =>
    `group flex min-h-11 items-center rounded-lg text-sm font-medium transition-colors ${
      isCompact ? 'justify-center px-0' : 'gap-3 px-3'
    } ${
      isActive
        ? 'bg-indigo-50 text-indigo-700'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
    }`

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
        id="admin-sidebar"
        aria-label="Admin navigation"
        style={{ '--sidebar-width': `${sidebar.width}px` }}
        className={`fixed inset-y-0 left-0 z-50 flex h-screen h-dvh shrink-0 w-72 flex-col overflow-hidden border-r border-slate-200 bg-slate-50 shadow-xl transition-[width,transform] duration-200 ease-out md:relative md:z-auto md:w-[var(--sidebar-width)] md:translate-x-0 md:shadow-none ${
          isMobileOpen ? 'translate-x-0' : '-translate-x-full'
        } ${sidebar.isResizing ? 'md:select-none md:transition-none' : ''}`}
      >
        {/* Pinned top section: brand header with the sidebar open/close control */}
        <div className={`flex h-14 shrink-0 items-center ${
          isCompact ? 'justify-center px-2' : 'gap-2 px-3'
        }`}>
          {isCompact ? (
            // Rail: the logo doubles as the "open sidebar" button; hovering swaps in the panel icon.
            <button
              type="button"
              onClick={sidebar.toggle}
              aria-label="Open sidebar"
              title="Open sidebar"
              aria-expanded={false}
              aria-controls="admin-sidebar"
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
              <div className="flex min-w-0 items-center gap-3">
                <BrandLockup className="px-1" />
              </div>
              <button
                type="button"
                onClick={sidebar.toggle}
                aria-label="Close sidebar"
                title="Close sidebar"
                aria-expanded={true}
                aria-controls="admin-sidebar"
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

        {/* Scrollable middle section: navigation (only this area scrolls) */}
        <nav className={`flex-1 min-h-0 overflow-x-hidden overflow-y-auto py-6 ${isCompact ? 'px-2' : 'px-3'}`}>
          {!isCompact && (
            <p className="mb-3 whitespace-nowrap px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Administration
            </p>
          )}
          <div className="space-y-1">
            {navigationItems.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                title={isCompact ? label : undefined}
                aria-label={label}
                onClick={() => setIsMobileOpen(false)}
                className={navLinkClass}
              >
                <Icon size={19} className="shrink-0" />
                {!isCompact && <span className="min-w-0 truncate">{label}</span>}
              </NavLink>
            ))}
          </div>
        </nav>

        {/* Pinned bottom section: footer actions */}
        <div className={`shrink-0 border-t border-slate-200 py-3 ${isCompact ? 'px-2' : 'px-3'}`}>
          <NavLink
            to="/"
            title={isCompact ? 'User Search' : undefined}
            aria-label="User Search"
            onClick={() => setIsMobileOpen(false)}
            className={({ isActive }) =>
              `flex min-h-11 items-center rounded-lg text-sm font-medium transition-colors ${
                isCompact ? 'justify-center px-0' : 'gap-3 px-3'
              } ${
                isActive
                  ? 'bg-indigo-50 text-indigo-700'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`
            }
          >
            <BookOpen size={19} className="shrink-0" />
            {!isCompact && <span className="truncate">User Search</span>}
          </NavLink>

          <div className={`mt-3 border-t border-slate-200 pt-3 ${isCompact ? 'flex justify-center' : ''}`}>
            <div
              className={`flex min-h-10 items-center text-slate-500 ${isCompact ? 'justify-center' : 'gap-3 px-3'}`}
              title={isCompact ? 'Admin Workspace' : undefined}
            >
              <Settings size={19} className="shrink-0 text-slate-400" />
              {!isCompact && <span className="truncate text-sm">Admin Workspace</span>}
            </div>
          </div>
        </div>

        {/* Drag from the right edge all the way down to icon-only width. */}
        <div
          {...sidebar.resizeHandleProps}
          className="group absolute right-0 top-0 z-30 hidden h-full w-[6px] cursor-col-resize touch-none md:block"
        >
          <span className="absolute inset-y-0 right-0 w-[2px] bg-transparent transition-colors group-hover:bg-indigo-400 group-focus-visible:bg-indigo-500" />
        </div>
      </aside>

      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {/* Borderless top row: no title bar, just the controls floating over the page */}
        <header className="flex h-14 shrink-0 items-center justify-between bg-transparent px-4 sm:px-6">
          <div className="flex min-w-0 items-center">
            <button
              type="button"
              onClick={() => setIsMobileOpen(true)}
              aria-label="Open navigation menu"
              aria-expanded={isMobileOpen}
              aria-controls="admin-sidebar"
              className="rounded-lg p-2 text-slate-600 transition hover:bg-slate-100 md:hidden"
            >
              <Menu size={21} />
            </button>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-700">A</div>
              <span className="hidden text-sm text-slate-600 sm:inline">Administrator</span>
            </div>
            <ThemeToggle />
          </div>
        </header>

        <main className="relative min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
