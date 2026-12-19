import { Link } from 'react-router-dom'

const NAV_ITEMS = [
  { key: 'workspace', label: 'Workspace', suffix: '' },
  { key: 'development', label: 'Development', suffix: '/development' },
  { key: 'experiments', label: 'Experiments', suffix: '/experiments' },
  { key: 'evaluations', label: 'Evaluation', suffix: '/evaluations' },
  { key: 'manuscripts', label: 'Manuscripts', suffix: '/manuscripts' },
]

export default function ResearchSubNav({ projectId, activeKey, includeWorkspace = false }) {
  if (!projectId) return null
  const items = includeWorkspace ? NAV_ITEMS : NAV_ITEMS.filter((item) => item.key !== 'workspace')

  return (
    <nav aria-label="Research project sections" className="flex flex-wrap items-center gap-1.5">
      {items.map((item) => {
        const isActive = item.key === activeKey
        return (
          <Link
            key={item.key}
            to={`/projects/${encodeURIComponent(projectId)}${item.suffix}`}
            aria-current={isActive ? 'page' : undefined}
            className={isActive ? 'ws-nav-pill ws-nav-pill-active' : 'ws-nav-pill'}
          >
            {item.label}
          </Link>
        )
      })}
    </nav>
  )
}
