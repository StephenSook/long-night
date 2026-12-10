import { dayNs, type Run } from './evidence'

export const weekNs = 7n * dayNs
export const rangeMax = 1_000_000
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

export function stackState(run: Run, time: bigint) {
  return { count: Number(time / weekNs), fallen: run.failure !== null && time >= run.failure }
}

export function blockOffset(runId: string, index: number): number {
  let hash = index + 1
  for (const character of runId) hash = Math.imul(hash ^ (character.codePointAt(0) ?? 0), 16777619)
  return (hash >>> 0) % 13 - 6
}
