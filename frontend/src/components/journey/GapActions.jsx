import MoreMenu from '../ui/MoreMenu'
import { gapActionPlan } from '../../utils/researchJourney'

// One recommended button for a gap, with every other allowed action under
// "More". onAction(action, gap) receives the workspace's action names;
// 'work_on_gap' is sent to onWork when given.
export default function GapActions({ gap, inChat = false, busy = false, onAction, onWork, size = 'sm', extra = null }) {
  const { primary, more } = gapActionPlan(gap, { inChat })
  const run = (action) => {
    if (action === 'work_on_gap' && onWork) onWork(gap)
    else onAction?.(action, gap)
  }
  const height = size === 'xs' ? '!min-h-6 px-2 py-0.5 text-[10px]' : '!min-h-7 px-2.5 text-[11px]'

  return (
    <div className="flex flex-wrap items-center gap-1">
      {primary && (
        <button
          type="button"
          disabled={busy}
          title={primary.hint}
          onClick={() => run(primary.action)}
          className={`ws-btn-primary ${height}`}
        >
          {primary.label}
        </button>
      )}
      {extra}
      <MoreMenu
        size={size}
        disabled={busy}
        label={primary ? 'More' : 'Actions'}
        items={more.map((item) => ({
          key: item.action,
          label: item.label,
          hint: item.hint,
          danger: item.action === 'discard',
          onClick: () => run(item.action),
        }))}
      />
    </div>
  )
}
