import { useEffect, useRef, useState } from 'react'
import { ChevronDown, MoreHorizontal } from 'lucide-react'

// A small "More" dropdown for secondary actions, so each screen can show one
// clear main button. items: [{ key, label, hint, onClick, disabled, danger }]
export default function MoreMenu({ items, label = 'More', size = 'sm', align = 'right', disabled = false }) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    function onPointer(event) {
      if (rootRef.current && !rootRef.current.contains(event.target)) setOpen(false)
    }
    function onKey(event) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const visible = (items || []).filter(Boolean)
  if (!visible.length) return null
  const height = size === 'xs' ? '!min-h-6 text-[10px]' : '!min-h-7 text-[11px]'

  return (
    <div ref={rootRef} className="relative inline-block">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((value) => !value)}
        className={`ws-btn-ghost inline-flex items-center gap-1 px-2 ${height}`}
      >
        {label ? <>{label}<ChevronDown size={11} /></> : <MoreHorizontal size={13} aria-label="More options" />}
      </button>
      {open && (
        <div
          role="menu"
          className={`ws-card absolute z-30 mt-1 w-64 p-1 shadow-xl ${align === 'left' ? 'left-0' : 'right-0'}`}
        >
          {visible.map((item) => (
            <button
              key={item.key}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => { setOpen(false); item.onClick?.() }}
              className="flex w-full flex-col items-start rounded-md px-2.5 py-1.5 text-left transition hover:bg-[var(--ws-input)] disabled:opacity-40"
            >
              <span className="text-xs font-medium" style={item.danger ? { color: 'var(--ws-error)' } : undefined}>
                {item.label}
              </span>
              {item.hint && <span className="text-[10px] leading-4 ws-subtle-text">{item.hint}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
