import { Link } from 'react-router-dom'
import { JOURNEY_STEPS } from '../../utils/researchJourney'

// The project's research journey as numbered steps, so a new user can see the
// order of the work and where they are. Every step stays reachable.
export default function ResearchSubNav({ projectId, activeKey, active }) {
  if (!projectId) return null
  const current = activeKey || active || ''
  const currentIndex = JOURNEY_STEPS.findIndex((step) => step.key === current)

  return (
    <nav aria-label="Research journey" className="ws-scrollbar flex min-w-0 items-center gap-1 overflow-x-auto">
      {JOURNEY_STEPS.map((step, index) => {
        const isActive = step.key === current
        const isPast = currentIndex > -1 && index < currentIndex
        return (
          <div key={step.key} className="flex shrink-0 items-center gap-1">
            {index > 0 && <span aria-hidden="true" className="h-px w-3 ws-divider" style={{ backgroundColor: 'var(--ws-border)' }} />}
            <Link
              to={`/projects/${encodeURIComponent(projectId)}${step.suffix}`}
              aria-current={isActive ? 'step' : undefined}
              title={step.hint}
              className={isActive ? 'ws-nav-pill ws-nav-pill-active gap-1.5' : 'ws-nav-pill gap-1.5'}
            >
              <span
                aria-hidden="true"
                className="inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-semibold"
                style={isActive
                  ? { backgroundColor: 'var(--ws-accent)', color: '#fff' }
                  : { border: `1px solid ${isPast ? 'var(--ws-accent-border)' : 'var(--ws-border)'}` }}
              >
                {index + 1}
              </span>
              {step.label}
            </Link>
          </div>
        )
      })}
    </nav>
  )
}
