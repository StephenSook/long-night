import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import { readRun } from '../src/evidence'
import {
  blockOffset, blockSlot, fallenPose, lastAt, milestones, motionPath, positionAtTime, rangeMax, samples, stackState,
  stopTime, timeAtPosition, weekNs,
} from '../src/replay-model'

async function load(file: string) {
  return readRun(readFileSync(new URL(`../public/evidence/${file}`, import.meta.url), 'utf8'))
}

it('uses the static path for reduced motion at every size', () => {
  expect(motionPath(true, true)).toBe('static')
  expect(motionPath(true, false)).toBe('static')
  expect(motionPath(false, false)).toBe('playback')
  expect(motionPath(false, true)).toBe('pinned')
})

it('lands a block each full week and falls only at the recorded failure', async () => {
  const run = await load('model-wrap.jsonl')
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

it('maps a time to a playhead position and back', async () => {
  const end = stopTime(await load('model-ward-quiet.jsonl'))
  expect(positionAtTime(end, 0n)).toBe(0)
  expect(positionAtTime(end, end)).toBe(rangeMax)
  expect(positionAtTime(0n, 0n)).toBe(0)
  const position = positionAtTime(end, end / 2n)
  expect(timeAtPosition(end, position)).toBeLessThanOrEqual(end / 2n)
  expect(end / 2n - timeAtPosition(end, position)).toBeLessThan(end / BigInt(rangeMax) + 1n)
})

it('takes every milestone from an event in the log', async () => {
  for (const file of ['model-ward-quiet.jsonl', 'model-wrap.jsonl']) {
    const run = await load(file)
    const cards = milestones(run)
    const readings = samples(run)
    expect(cards[0]).toMatchObject({ at: 0n, kind: 'start' })
    expect(cards.at(-1)).toMatchObject({ at: run.failure, kind: 'end' })
    const inner = cards.slice(1, -1)
    expect(inner.length).toBeGreaterThan(0)
    expect(inner.length).toBeLessThanOrEqual(3)
    for (const card of inner) {
      expect(card.kind).toBe('reading')
      expect(readings).toContain(card.sample)
      expect(card.at).toBe(card.sample?.vns)
    }
    const times = cards.map((card) => card.at)
    expect(times).toEqual([...times].sort((left, right) => (left < right ? -1 : left > right ? 1 : 0)))
    expect(new Set(times).size).toBe(times.length)
  }
})

it('reads the last recorded sample at or before a time', async () => {
  const run = await load('model-ward-quiet.jsonl')
  const readings = samples(run)
  expect(readings.every((event) => event.kind === 'table_used')).toBe(true)
  expect(lastAt(readings, -1n)).toBeUndefined()
  expect(lastAt(readings, readings[5].vns)).toBe(readings[5])
  expect(lastAt(readings, readings[6].vns - 1n)).toBe(readings[5])
  expect(lastAt(readings, stopTime(run))).toBe(readings.at(-1))
})

it('stacks four weeks to a column', () => {
  expect(blockSlot(0)).toEqual({ column: 0, row: 0 })
  expect(blockSlot(3)).toEqual({ column: 0, row: 3 })
  expect(blockSlot(4)).toEqual({ column: 1, row: 0 })
})

it('falls the same way for the same run ID, inside fixed bounds', () => {
  const poses = (id: string) => Array.from({ length: 40 }, (_, index) => fallenPose(id, index))
  expect(poses('run-a')).toEqual(poses('run-a'))
  expect(poses('run-a')).not.toEqual(poses('run-b'))
  for (const pose of poses('run-a')) {
    expect(Math.abs(pose.shift)).toBeLessThanOrEqual(1)
    expect(Math.abs(pose.turn)).toBeGreaterThanOrEqual(24)
    expect(Math.abs(pose.turn)).toBeLessThanOrEqual(85)
    expect([0, 1, 2]).toContain(pose.layer)
  }
})
