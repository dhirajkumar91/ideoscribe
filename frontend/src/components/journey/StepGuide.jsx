import { ArrowRight, CheckCircle2, Compass, Lock } from 'lucide-react'

// A short "what is this step / what do I do now" box at the top of a step or
// dashboard. guide: { title, why, todo, done, blocked, number, total, next }.
// onNext runs when the user continues; nextLabel overrides the button text.
export default function StepGuide({ guide, onNext = null, nextLabel = null, nextAction = null }) {
  if (!guide) return null
  const Icon = guide.blocked ? Lock : guide.done ? CheckCircle2 : Compass
  const accent = guide.done ? 'var(--ws-success)' : guide.blocked ? 'var(--ws-text-muted)' : 'var(--ws-accent)'
  const label = nextLabel || (guide.next ? `Continue to step ${guide.next.number}: ${guide.next.title}` : null)

  return (
    <div className="@container">
    <section
      data-testid="step-guide"
      aria-label="What to do in this step"
      className="ws-card flex flex-col gap-3 p-4 @2xl:flex-row @2xl:items-center @2xl:justify-between"
      style={{ borderColor: guide.done ? 'color-mix(in srgb, var(--ws-success) 40%, transparent)' : 'var(--ws-accent-border)' }}
    >
      <div className="flex min-w-0 gap-3">
        <Icon size={20} className="mt-0.5 shrink-0" style={{ color: accent }} />
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold ws-title">
            {guide.number ? `Step ${guide.number} of ${guide.total}: ` : ''}{guide.title}
          </p>
          <p className="text-xs leading-5 ws-muted">{guide.why}</p>
          {guide.todo && (
            <p className="text-xs leading-5 ws-title">
              <span className="font-semibold" style={{ color: accent }}>{guide.done ? 'Done. ' : 'What to do now: '}</span>
              {guide.todo}
            </p>
          )}
        </div>
      </div>
      {guide.done && (nextAction || (label && onNext)) && (
        <div className="@2xl:shrink-0">
          {nextAction || (
            <button
              type="button"
              disabled={guide.next && !guide.next.accessible}
              onClick={onNext}
              className="ws-btn-primary inline-flex max-w-full items-center gap-1.5 px-3.5 py-2 text-left text-xs"
            >
              {label} <ArrowRight size={13} />
            </button>
          )}
        </div>
      )}
    </section>
    </div>
  )
}
