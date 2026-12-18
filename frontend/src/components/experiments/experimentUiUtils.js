export function statusBadgeClass(status) {
  switch (status) {
    case 'succeeded':
    case 'active':
    case 'completed':
      return 'border-emerald-500/35 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
    case 'running':
    case 'preparing':
    case 'queued':
      return 'border-purple-500/35 bg-purple-500/12 text-purple-700 dark:text-purple-300'
    case 'failed':
    case 'timed_out':
    case 'worker_interrupted':
    case 'rejected':
      return 'border-red-500/35 bg-red-500/12 text-red-700 dark:text-red-300'
    case 'archived':
    case 'cancelled':
    case 'cancelling':
      return 'ws-badge'
    default:
      return 'ws-badge'
  }
}
