// Plain-language guidance for the research journey: the ordered project steps,
// what each gap can do next, and the follow-up suggestions shown under replies.
// Pure functions only, so the rules are easy to test and reuse across pages.

// Running experiments and reviewing results happen in the last step of
// "Plan & build"; their detailed pages open from there, not from this bar.
export const JOURNEY_STEPS = [
  { key: 'workspace', suffix: '', label: 'Papers & gaps', hint: 'Add your papers, find research gaps and confirm the one you will work on.' },
  { key: 'development', suffix: '/development', label: 'Plan & build', hint: 'Turn the confirmed gap into a hypothesis, a method, a model and code, then run the experiments and review the results.' },
  { key: 'manuscripts', suffix: '/manuscripts', label: 'Write paper', hint: 'Draft, review and download your research paper.' },
]

// What each gap status means, in words a new user understands.
export const GAP_STATUS_LABELS = {
  active: 'New',
  investigating: 'Exploring',
  verified: 'Confirmed',
  discarded: 'Discarded',
}

export function gapStatusLabel(status) {
  return GAP_STATUS_LABELS[status || 'active'] || String(status || 'New').replaceAll('_', ' ')
}

export const GAP_ACTION_LABELS = {
  work_on_gap: 'Work on this gap',
  verify: 'Check if it’s still open',
  finalize: 'Confirm this gap',
  recover: 'Finish confirming',
  develop: 'Start building on this gap',
  write_paper: 'Write a paper on this gap',
  reopen: 'Reopen to keep exploring',
  edit: 'Edit wording',
  split: 'Split into smaller gaps',
  create_related: 'Add a related gap',
  discard: 'Discard',
  restore: 'Restore',
}

export const GAP_ACTION_HINTS = {
  work_on_gap: 'Open a chat focused on this gap.',
  verify: 'Search the literature (AI, web or both) to see whether someone already solved it.',
  finalize: 'Lock this version of the gap so you can build on it.',
  recover: 'This gap is confirmed but its locked version is missing. Finish confirming it to continue.',
  develop: 'Move on to planning your hypothesis, method and model.',
  write_paper: 'Draft a research paper (a proposal) from this gap and your project’s papers.',
  reopen: 'Unlock the gap to keep refining it.',
  edit: 'Change the title, description or research question.',
  split: 'Break a broad gap into narrower ones.',
  create_related: 'Add another gap linked to this one.',
  discard: 'Hide this gap. You can restore it later.',
  restore: 'Bring this discarded gap back.',
}

function allowedActions(gap) {
  if (!gap) return []
  if (Array.isArray(gap.allowed_actions)) return gap.allowed_actions
  // Older payloads do not list actions: derive them from the status.
  if (gap.is_discarded || gap.status === 'discarded') return ['restore']
  if (gap.status === 'verified') return ['reopen', 'create_related', 'proceed_to_development']
  return ['work_on_gap', 'verify', 'edit', 'split', 'create_related', 'discard', 'finalize']
}

export function isDevelopmentEligible(gap) {
  return Boolean(
    gap?.id &&
    gap.status === 'verified' &&
    !gap.is_discarded &&
    gap.development_eligible === true &&
    gap.approved_snapshot_id &&
    allowedActions(gap).includes('proceed_to_development'),
  )
}

export function needsConfirmationRecovery(gap) {
  return Boolean(gap?.id && gap.status === 'verified' && !gap.is_discarded && !isDevelopmentEligible(gap))
}

function wasChecked(gap) {
  const status = String(gap?.verification_status || 'unverified').toLowerCase()
  return status !== 'unverified' && status !== 'pending' && status !== ''
}

// Splits a gap's actions into the single recommended next step and the rest.
// `inChat` is true when the gap is already open in the chat, so "Work on this
// gap" is not offered again. Each action is { action, label, hint }, where
// action is the name the workspace's gap handler expects.
export function gapActionPlan(gap, { inChat = false } = {}) {
  if (!gap?.id) return { primary: null, more: [] }
  const allowed = new Set(allowedActions(gap))
  const make = (action, labelKey = action) => ({ action, label: GAP_ACTION_LABELS[labelKey], hint: GAP_ACTION_HINTS[labelKey] })
  const verified = gap.status === 'verified'

  let primary = null
  if (allowed.has('restore')) primary = make('restore')
  else if (needsConfirmationRecovery(gap)) primary = make('finalize', 'recover')
  else if (isDevelopmentEligible(gap)) primary = make('develop')
  else if (!inChat && allowed.has('work_on_gap')) primary = make('work_on_gap')
  else if (!verified && allowed.has('verify') && !wasChecked(gap)) primary = make('verify')
  else if (!verified && allowed.has('finalize')) primary = make('finalize')
  else if (!verified && allowed.has('verify')) primary = make('verify')

  const order = ['work_on_gap', 'verify', 'finalize', 'edit', 'split', 'create_related', 'reopen', 'discard']
  const more = [
    ...(isDevelopmentEligible(gap) ? ['write_paper'] : []), // any confirmed gap can become a paper
    ...order.filter((name) => allowed.has(name)),
  ]
    .filter((name) => !(name === 'work_on_gap' && inChat))
    .filter((name) => !(name === 'finalize' && verified))
    .filter((name) => name !== primary?.action)
    .map((name) => make(name))
  return { primary, more }
}

// Follow-up suggestions under the latest reply. Each item is one of:
//   { type: 'prompt', label, prompt }   ask the assistant this question
//   { type: 'gap', label, action, gap } run a gap action
//   { type: 'upload' | 'find_gaps' | 'compare' | 'open_gaps', label }
// The first item marked primary is the recommended next step.
export function suggestNextSteps({ scope = 'project', paperCount = 0, gaps = [], activeGap = null } = {}) {
  if (scope === 'general') return []
  if (!paperCount) {
    return [{ type: 'upload', label: 'Upload your first paper (PDF)', primary: true }]
  }

  if (activeGap?.id) {
    const { primary } = gapActionPlan(activeGap, { inChat: true })
    const steps = []
    if (activeGap.status === 'verified') {
      if (primary) steps.push({ type: 'gap', label: primary.label, action: primary.action, gap: activeGap, primary: true })
      steps.push({ type: 'prompt', label: 'Summarise this gap for my thesis', prompt: 'Summarise this research gap in one clear paragraph I could use in my thesis introduction.' })
      return steps
    }
    steps.push({ type: 'prompt', label: 'Explain this gap in simple terms', prompt: 'Explain this research gap in detail with technical challenges.' })
    steps.push({ type: 'prompt', label: 'What else could explain it?', prompt: 'Identify alternative explanations or confounding factors for this gap.' })
    if (primary) steps.push({ type: 'gap', label: primary.label, action: primary.action, gap: activeGap, primary: true })
    if (primary?.action === 'verify') {
      steps.push({ type: 'gap', label: GAP_ACTION_LABELS.finalize, action: 'finalize', gap: activeGap })
    }
    return steps
  }

  const openGaps = gaps.filter((gap) => !gap.is_discarded && gap.status !== 'discarded')
  if (!openGaps.length) {
    const steps = [
      { type: 'find_gaps', label: 'Find research gaps in my papers', primary: true },
      { type: 'prompt', label: 'Summarise my papers', prompt: 'Summarise the key contributions, methods and limitations of my project papers.' },
    ]
    if (paperCount >= 2) steps.push({ type: 'compare', label: 'Compare my papers' })
    return steps
  }

  const steps = [{ type: 'prompt', label: 'Which gap should I work on first?', prompt: 'Which of my research gaps should I work on first, and why?' }]
  const ready = openGaps.find((gap) => isDevelopmentEligible(gap))
  const next = ready || openGaps.find((gap) => gap.id && allowedActions(gap).includes('work_on_gap'))
  if (ready) {
    steps.unshift({ type: 'gap', label: `${GAP_ACTION_LABELS.develop}: ${shortTitle(ready)}`, action: 'develop', gap: ready, primary: true })
  } else if (next) {
    steps.unshift({ type: 'gap', label: `Work on: ${shortTitle(next)}`, action: 'work_on_gap', gap: next, primary: true })
  }
  steps.push({ type: 'open_gaps', label: `See all ${openGaps.length} gap${openGaps.length === 1 ? '' : 's'}` })
  return steps
}

function shortTitle(gap) {
  const title = String(gap.title || gap.gap_title || 'this gap')
  return title.length > 48 ? `${title.slice(0, 45).trimEnd()}…` : title
}

// The three getting-started steps on an empty project chat.
export function gettingStartedChecklist({ paperCount = 0, gaps = [] } = {}) {
  const hasGaps = gaps.some((gap) => !gap.is_discarded && gap.status !== 'discarded')
  const hasConfirmed = gaps.some((gap) => gap.status === 'verified' && !gap.is_discarded)
  return [
    { key: 'papers', label: 'Add the papers you are reading', done: paperCount > 0 },
    { key: 'gaps', label: 'Let the assistant find research gaps in them', done: hasGaps },
    { key: 'confirm', label: 'Pick one gap, check it and confirm it', done: hasConfirmed },
  ]
}
