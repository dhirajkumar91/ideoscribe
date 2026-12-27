// A row of tabs that splits a long page into a few named parts.
// tabs: [{ key, label, hint }]
export default function SectionTabs({ tabs, active, onChange, label = 'Sections' }) {
  return (
    <div role="tablist" aria-label={label} className="ws-scrollbar flex gap-1.5 overflow-x-auto border-b ws-border-subtle pb-2.5 text-xs">
      {tabs.map((tab) => (
        <button
          key={tab.key}
          type="button"
          role="tab"
          aria-selected={active === tab.key}
          title={tab.hint}
          onClick={() => onChange(tab.key)}
          className={`ws-nav-pill shrink-0 ${active === tab.key ? 'ws-nav-pill-active' : ''}`}
        >
          {tab.label}
        </button>
      ))}
    </div>
  )
}
