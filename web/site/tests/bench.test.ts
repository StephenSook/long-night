import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { benchSteps, benchStory, readBenches, showsRestart, virtualDay } from '../src/bench'
import { faultHashRow, startMode, type Fault } from '../src/panel-protocol'

const index = () => JSON.parse(readFileSync(new URL('../public/evidence/bench/index.json', import.meta.url), 'utf8'))
const benches = readBenches(index())

describe('recorded twin benches', () => {
  it('reads the committed frames with the live protocol parser, the watchdog bench first', () => {
    expect(benches.map((bench) => bench.id)).toEqual(['bench-20261211T065311Z', 'ln-t1-20261211T073206Z'])
    for (const bench of benches) {
      expect(bench.events[0].type).toBe('hello')
      expect(bench.events.every((event) => ['hello', 'twin', 'fault', 'watchdog'].includes(event.type))).toBe(true)
      expect(bench.source).toMatch(/^evidence\/(bench|film)\/[^/]+\/frames\.jsonl$/)
    }
  })

  it('tells the bench as recorded: fault day, a new aged PID, restarts 1, the real-time PID unchanged', () => {
    const story = benchStory(benches[0])
    expect(story.fault && virtualDay(story.fault)).toBe('170.666667')
    expect(story.fault?.defect).toBe('table')
    expect(story.rt).toEqual({ pid: 22147102, restarts: 0, steady: true })
    expect(story.aged?.before.pid).toBe(22253601)
    expect(story.aged?.after?.pid).toBe(22392864)
    expect(story.aged?.after?.restarts).toBe(1)
    expect(story.aged?.newPid).toBe(true)
    expect(story.aged?.newBinary).toBe(false)
    expect(story.watchdog).toEqual(['UP', 'DOWN', 'UP'])
    expect(showsRestart(story)).toBe(true)
    expect(benches[0].checks).toMatchObject({ passed: 25, total: 25, source: 'evidence/bench/runs.json' })
  })

  it('tells the film take the same way with its own PIDs', () => {
    const story = benchStory(benches[1])
    expect([story.rt?.pid, story.aged?.before.pid, story.aged?.after?.pid]).toEqual([6094878, 6201377, 6344736])
    expect(benches[1].records.map((record) => record.name)).toEqual(['slm.log', 'pidin-before.txt', 'pidin-after.txt'])
    expect(benches[1].checks).toBeUndefined()
  })

  it('walks the bench in recorded order', () => {
    expect(benchSteps(benches[0]).map((step) => step.title)).toEqual([
      'Both copies alive', 'Planted fault on virtual day 170.666667', 'ventd-aged stopped', 'ventd-aged is back',
      'Watchdog down', 'Watchdog up again',
    ])
    const steps = benchSteps(benches[0])
    expect(steps.at(-1)?.through).toBe(benches[0].events.length - 1)
    expect(steps[3].detail).toBe('New PID 22392864. Restarts 1. ventd-rt still PID 22147102, restarts 0.')
    // Only a bench whose own checks tested the watchdog says the stop was on purpose.
    expect(steps[4].detail).toContain('on purpose')
    const untested = { ...benches[0], checks: undefined }
    expect(benchSteps(untested)[4].detail).toBe('The bridge saw no fresh beat.')
  })

  it('does not claim a restart the frames do not show', () => {
    const cut = { ...benches[0], events: benches[0].events.filter((event) => !(event.type === 'twin' && event.restarts > 0)) }
    expect(showsRestart(benchStory(cut))).toBe(false)
    const rt = benches[0].events.find((event) => event.type === 'twin' && event.twin === 'rt')
    if (rt?.type !== 'twin') throw new Error('The bench has no real-time frame')
    // A second real-time frame with another PID means that copy restarted too: the claim no longer holds.
    const moved = { ...benches[0], events: [...benches[0].events, { ...rt, pid: 1, restarts: 1 }] }
    expect(showsRestart(benchStory(moved))).toBe(false)
  })

  it('refuses a guest date frame, a frame that breaks the protocol, and a guest that is not QNX', () => {
    const withDate = index()
    withDate.benches[0].frames.push({ event: 'date', data: { v: 1, guest_date: 'Fri Dec 11 06:53:11 UTC 2026' } })
    expect(() => readBenches(withDate)).toThrow('state frames only')
    const broken = index()
    broken.benches[0].frames[1].data.pid = 0
    expect(() => readBenches(broken)).toThrow()
    const other = index()
    other.benches[0].frames[0].data.guest_uname = 'Linux test'
    expect(() => readBenches(other)).toThrow('QNX guest')
  })
})

describe('where the panel starts', () => {
  it('opens a public page on the recorded bench and calls no local address', () => {
    expect(startMode('long-night-web.vercel.app', '')).toBe('replay')
    expect(startMode('example.org', '?x=1')).toBe('replay')
  })

  it('tries the live bridge on the bench machine, or when asked', () => {
    expect(startMode('127.0.0.1', '')).toBe('live')
    expect(startMode('localhost', '')).toBe('live')
    expect(startMode('long-night-web.vercel.app', '?live=1')).toBe('live')
    expect(startMode('127.0.0.1', '?source=replay')).toBe('replay')
  })

  it('says a recorded bench sent no hash, and names the event hash when a bench sent one', () => {
    const fault: Fault = { type: 'fault', twin: 'aged', defect: 'table', virtual_day: 170.666667, receipt_sha256: null }
    expect(faultHashRow(fault, true)).toEqual({ label: 'Event SHA-256', value: 'None sent in this recorded bench' })
    expect(faultHashRow({ ...fault, receipt_sha256: 'a'.repeat(64) }, true)).toEqual({ label: 'Event SHA-256', value: 'a'.repeat(64) })
    expect(faultHashRow(fault).value).toBe('Not sent yet. The bridge sends it once warpd closes the run log.')
  })
})
