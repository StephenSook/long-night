import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import { readRun } from '../src/evidence'
import { blockOffset, motionPath, rangeMax, stackState, stopTime, timeAtPosition, weekNs } from '../src/replay-model'

it('uses the static path for reduced motion at every size', () => {
  expect(motionPath(true, true)).toBe('static')
  expect(motionPath(true, false)).toBe('static')
  expect(motionPath(false, false)).toBe('playback')
  expect(motionPath(false, true)).toBe('pinned')
})

it('lands a block each full week and falls only at the recorded failure', async () => {
  const text = readFileSync(new URL('../public/evidence/model-wrap.jsonl', import.meta.url), 'utf8')
  const run = await readRun(text)
  const end = stopTime(run)
  expect(end).toBe(run.failure)
  expect(stackState(run, weekNs - 1n)).toEqual({ count: 0, fallen: false })
  expect(stackState(run, weekNs)).toEqual({ count: 1, fallen: false })
  expect(stackState(run, end - 1n).fallen).toBe(false)
  expect(stackState(run, timeAtPosition(end, rangeMax)).fallen).toBe(true)
  expect(stackState(run, 0n)).toEqual({ count: 0, fallen: false })
})

it('reproduces the offset series from the run ID', () => {
  const offsets = (id: string) => Array.from({ length: 20 }, (_, index) => blockOffset(id, index))
  expect(offsets('run-a')).toEqual(offsets('run-a'))
  expect(offsets('run-a')).not.toEqual(offsets('run-b'))
})
