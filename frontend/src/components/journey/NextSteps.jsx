import { ArrowRight } from 'lucide-react'

// "What next?" chips shown under the latest reply. steps come from
// suggestNextSteps(); onPick(step) runs the chosen one.
export default function NextSteps({ steps, onPick, disabled = false, title = 'Suggested next steps' }) {
  if (!steps?.length) return null
  return (
    <div data-testid="next-steps" className="mt-3">
      <p className="mb-1.5 text-[11px] font-medium ws-subtle-text">{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {steps.map((step, index) => (
          <button
            key={`${step.type}-${step.action || ''}-${index}`}
            type="button"
            disabled={disabled}
            onClick={() => onPick(step)}
            className={`${step.primary ? 'ws-btn-primary' : 'ws-btn-secondary'} inline-flex !min-h-8 items-center gap-1.5 rounded-full px-3 text-xs disabled:opacity-50`}
          >
            {step.label}
            {step.primary && <ArrowRight size={12} />}
          </button>
        ))}
      </div>
    </div>
  )
}
