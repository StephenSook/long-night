import { dayNs, type Run, type RunEvent } from './evidence'

export const weekNs = 7n * dayNs
export const rangeMax = 1_000_000
export const weeksPerColumn = 4
export type MotionPath = 'static' | 'playback' | 'pinned'

export function motionPath(reduced: boolean, roomy: boolean): MotionPath {
  if (reduced) return 'static'
  return roomy ? 'pinned' : 'playback'
}

export function stopTime(run: Run): bigint {
  return run.failure ?? (run.last > 0n ? run.last : 0n)
}

export function timeAtPosition(end: bigint, position: number): bigint {
  const ticks = Math.min(rangeMax, Math.max(0, Math.round(position)))
  return end * BigInt(ticks) / BigInt(rangeMax)
}

export function positionAtTime(end: bigint, time: bigint): number {
  return end > 0n ? Number(time * BigInt(rangeMax) / end) : 0
}

export function stackState(run: Run, time: bigint) {
  return { count: Number(time / weekNs), fallen: run.failure !== null && time >= run.failure }
}

/** The recorded readings the clock can show: table occupancy or counter reads. */
export function samples(run: Run): RunEvent[] {
  const end = stopTime(run)
  return run.events.filter((event) => event.vns <= end &&
    (run.case === 'wrap' ? event.kind === 'read' && typeof event.detail.tick === 'bigint' : event.kind === 'table_used'))
}

/** The last event at or before a time. Events are in time order. */
export function lastAt(events: RunEvent[], time: bigint): RunEvent | undefined {
  let start = 0
  let end = events.length
  while (start < end) {
    const middle = Math.floor((start + end) / 2)
    if (events[middle].vns <= time) start = middle + 1
    else end = middle
  }
  return start > 0 ? events[start - 1] : undefined
}

export interface Milestone {
  at: bigint
  kind: 'start' | 'reading' | 'end'
  sample?: RunEvent
}

/**
 * Cards for the clock: the start, recorded readings on the way and the stop.
 * A short run shows every reading. A long run shows the readings at each quarter.
 */
export function milestones(run: Run): Milestone[] {
  const end = stopTime(run)
  const readings = samples(run)
  const inner = readings.filter((event) => event.vns > 0n && event.vns < end)
  const picked = inner.length <= 3 ? inner :
    [1, 2, 3].map((quarter) => inner[Math.floor(inner.length * quarter / 4)])
  return [
    { at: 0n, kind: 'start', sample: lastAt(readings, 0n) },
    ...picked.map((sample): Milestone => ({ at: sample.vns, kind: 'reading', sample })),
    { at: end, kind: 'end', sample: lastAt(readings, end) },
  ]
}

function seed(runId: string, index: number): number {
  let hash = index + 1
  for (const character of runId) hash = Math.imul(hash ^ (character.codePointAt(0) ?? 0), 16777619)
  return hash >>> 0
}

export function blockOffset(runId: string, index: number): number {
  return seed(runId, index) % 13 - 6
}

/** Where a week block sits in the standing stack: four weeks to a column. */
export function blockSlot(index: number) {
  return { column: Math.floor(index / weeksPerColumn), row: index % weeksPerColumn }
}

/**
 * Where a block lies after the stack falls. The run ID is the only seed,
 * so the same run always falls the same way.
 */
export function fallenPose(runId: string, index: number) {
  const hash = seed(runId, index)
  const turn = 24 + (hash >>> 4) % 62
  return {
    shift: ((hash >>> 12) % 201 - 100) / 100,
    turn: hash & 1 ? turn : -turn,
    layer: (hash >>> 20) % 3,
  }
}
