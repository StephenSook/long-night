import { formatDay, type Run, type RunCase, type RunEvent } from '../evidence'
import type { Milestone } from '../replay-model'

export const titles: Record<RunCase, string> = { table: 'Alarm table', wrap: 'Signed counter', none: 'Fixed build' }
export const descriptions: Record<RunCase, string> = {
  table: 'Old alarms stay in the table until it runs out of room.',
  wrap: 'An uptime counter wraps from positive to negative.',
  none: 'Alarms are freed as they are handled.',
}
export const failureWords: Record<RunCase, string> = {
  table: 'The alarm table is full.',
  wrap: 'The counter wrapped.',
  none: 'The run stopped.',
}
export const number = new Intl.NumberFormat('en-US')

export function reading(event: RunEvent | undefined): string {
  if (!event) return 'No reading at this point'
  const { used, capacity, tick } = event.detail
  if (typeof used === 'bigint' && typeof capacity === 'bigint') {
    return `${number.format(used)} of ${number.format(capacity)} alarm slots used`
  }
  if (typeof tick === 'bigint') return `Recorded counter ${number.format(tick)}`
  return event.kind
}

/** Share of the table in use, from 0 to 1, when the reading has one. */
export function fill(event: RunEvent | undefined): number | undefined {
  if (!event) return undefined
  const { used, capacity } = event.detail
  if (typeof used !== 'bigint' || typeof capacity !== 'bigint' || capacity === 0n) return undefined
  return Number(used * 10_000n / capacity) / 10_000
}

export function milestoneTitle(run: Run, milestone: Milestone): string {
  if (milestone.kind === 'start') return 'Run starts'
  if (milestone.kind === 'end') return run.failure === null ? 'Run ends' : 'Planted failure'
  const share = fill(milestone.sample)
  if (share !== undefined) return `Alarm table ${Math.round(share * 100)}% full`
  return run.case === 'wrap' ? 'Before the wrap' : 'Reading'
}

export function failureLine(run: Run): string {
  return run.failure === null ? 'No failure recorded' : `Day ${formatDay(run.failure)}. ${failureWords[run.case]}`
}
