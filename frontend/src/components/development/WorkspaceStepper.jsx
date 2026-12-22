import { CheckCircle2, CircleDot, Lock } from 'lucide-react'
import { DEVELOPMENT_STAGES } from '../../utils/gapDevelopment'

const STAGE_DESCRIPTIONS = {
  hypothesis: 'Formulate & approve falsifiable claims',
  solution_design: 'Select scratch, hybrid, or adapted strategy',
  methodology: 'Specify data, splits, metrics & ablations',
  architecture: 'Design & statically validate neural graph',
  experiment_planning: 'Bind dataset, split & compute environment',
  implementation: 'Generate code & run sandbox validation',
  evaluation: 'Execute experiments & analyze metrics',
}

export default function WorkspaceStepper({
  workspace,
  activeStage,
  accessMap,
  progress,
  onSelectStage,
}) {
  const statuses = workspace?.stage_statuses || {}

  return (
    <div className="ws-card overflow-hidden">
      <div
        className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5"
        style={{ borderColor: 'var(--ws-border-subtle)' }}
      >
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium ws-title">Research Development Pipeline</span>
          <span className="font-mono text-[11px] tabular-nums ws-muted">
            {progress.completedCount}/{progress.totalCount} stages completed
          </span>
        </div>
        <div className="flex items-center gap-3">
          <div className="h-1.5 w-32 overflow-hidden rounded-full" style={{ backgroundColor: 'var(--ws-input)' }}>
            <div
              className="h-full rounded-full transition-all duration-300"
              style={{ width: `${progress.percent}%`, backgroundColor: 'var(--ws-accent)' }}
            />
          </div>
          <span className="font-mono text-xs font-semibold tabular-nums ws-title">
            {progress.percent}%
          </span>
        </div>
      </div>

      <nav aria-label="Development workflow stages" className="ws-scrollbar flex gap-2 overflow-x-auto p-3 lg:grid lg:grid-cols-7 lg:overflow-visible">
        {DEVELOPMENT_STAGES.map((stage) => {
          const st = statuses[stage.key] || 'not_started'
          const access = accessMap?.[stage.key] || { accessible: true, blockedReason: '' }
          const isCurrent = activeStage === stage.key
          const isCompleted = st === 'completed'
          const isInProgress = st === 'in_progress'
          const blocked = !access.accessible

          let borderColor = 'var(--ws-border-subtle)'
          let bgColor = 'var(--ws-card-inset)'
          let iconEl = <span className="font-mono text-[11px] ws-subtle-text">0{stage.order}</span>

          if (isCurrent) {
            borderColor = 'var(--ws-accent)'
            bgColor = 'var(--ws-accent-soft)'
          } else if (isCompleted) {
            borderColor = 'rgb(16 185 129 / 38%)'
          }

          if (isCompleted) {
            iconEl = <CheckCircle2 size={14} className="text-emerald-400 shrink-0" />
          } else if (isInProgress) {
            iconEl = <CircleDot size={14} className="text-cyan-400 shrink-0" />
          } else if (blocked) {
            iconEl = <Lock size={12} className="ws-subtle-text shrink-0" />
          }

          return (
            <button
              key={stage.key}
              type="button"
              disabled={blocked}
              aria-current={isCurrent ? 'step' : undefined}
              title={blocked ? access.blockedReason : `${stage.label} — ${STAGE_DESCRIPTIONS[stage.key]}`}
              onClick={() => {
                if (!blocked) onSelectStage(stage.key)
              }}
              className="flex min-w-[155px] shrink-0 flex-col items-start justify-between rounded-lg border px-3 py-2.5 text-left transition-colors lg:min-w-0 disabled:cursor-not-allowed disabled:opacity-50 hover:enabled:bg-[#292929]"
              style={{ borderColor, backgroundColor: bgColor }}
            >
              <div className="flex w-full items-center justify-between gap-1.5">
                <span className="font-mono text-[10px] font-semibold uppercase tracking-wider ws-muted">
                  Stage {stage.order}
                </span>
                {iconEl}
              </div>
              <div className="mt-1.5 w-full truncate text-xs font-medium ws-title">
                {stage.shortLabel}
              </div>
              <div className="mt-0.5 w-full truncate text-[10px] ws-subtle-text">
                {STAGE_DESCRIPTIONS[stage.key]}
              </div>
            </button>
          )
        })}
      </nav>
    </div>
  )
}
