import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import { readRun, type Entry } from '../src/evidence'
import { Player, type Frame, type RenderOptions, type Replay } from '../src/home/player'
import { stopTime } from '../src/replay-model'

const entry: Entry = { file: 'model-wrap.jsonl', source: 'reference-model', replay: true, repo: 'web/site/public/evidence/model-wrap.jsonl' }

async function replay(): Promise<Replay> {
  const run = await readRun(readFileSync(new URL('../public/evidence/model-wrap.jsonl', import.meta.url), 'utf8'))
  return { entry, run }
}

function open(reduced: boolean, picked: Replay) {
  const frames: [Frame, RenderOptions][] = []
  const player = new Player([picked], { matches: reduced } as MediaQueryList)
  player.add({ render: (frame, options) => frames.push([frame, options]) })
  player.activate(picked)
  return frames
}

it('opens on the recorded failure under reduced motion, never on a frozen start', async () => {
  const picked = await replay()
  const [frame, options] = open(true, picked).at(-1) ?? []
  expect(frame?.time).toBe(stopTime(picked.run))
  expect(frame?.fallen).toBe(true)
  expect(frame?.ended).toBe(true)
  // The result is on screen already, so loading the page does not announce it.
  expect(options?.announce).toBe(false)
})

it('opens on day 0 when motion is allowed, so Play and scroll run the night', async () => {
  const [frame] = open(false, await replay()).at(-1) ?? []
  expect(frame?.time).toBe(0n)
  expect(frame?.fallen).toBe(false)
})
