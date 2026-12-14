import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { benchSteps, benchStory, readBenches, showsRestart, virtualDay } from '../src/bench'
import { faultHashRow, startMode, type Fault } from '../src/panel-protocol'

const index = () => JSON.parse(readFileSync(new URL('../public/evidence/bench/index.json', import.meta.url), 'utf8'))
const benches = readBenches(index())
const bench = (id: string) => {
  const found = benches.find((item) => item.id === id)
  if (!found) throw new Error(`No bench ${id}`)
  return found
}
const fkey = bench('twin-fkey-panel-20261212T030730Z')
const watchdogBench = bench('bench-20261211T065311Z')
const film = bench('ln-t1-20261211T073206Z')

describe('recorded twin benches', () => {
  it('reads the committed frames with the live protocol parser, the F-key bench first as the default', () => {
    expect(benches.map((item) => item.id)).toEqual(['twin-fkey-panel-20261212T030730Z', 'bench-20261211T065311Z', 'ln-t1-20261211T073206Z'])
    for (const item of benches) {
      expect(item.events[0].type).toBe('hello')
      expect(item.events.every((event) => ['hello', 'twin', 'fault', 'watchdog'].includes(event.type))).toBe(true)
      expect(item.source).toMatch(/^evidence\/(bench|film|fkey-panel)\/[^/]+\/frames\.jsonl$/)
    }
  })

  it('tells the bench as recorded: fault day, a new aged PID, restarts 1, the real-time PID unchanged', () => {
    const story = benchStory(watchdogBench)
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
    expect(watchdogBench.checks).toMatchObject({ passed: 25, total: 25, source: 'evidence/bench/runs.json' })
    expect(watchdogBench.fkey).toBeUndefined()
    expect(watchdogBench.agedRuns).toBeUndefined()
  })

  it('tells the film take the same way with its own PIDs', () => {
    const story = benchStory(film)
    expect([story.rt?.pid, story.aged?.before.pid, story.aged?.after?.pid]).toEqual([6094878, 6201377, 6344736])
    expect(film.records.map((record) => record.name)).toEqual(['slm.log', 'pidin-before.txt', 'pidin-after.txt'])
    expect(film.checks).toBeUndefined()
  })

  it('walks the bench in recorded order', () => {
    expect(benchSteps(watchdogBench).map((step) => step.title)).toEqual([
      'Both copies alive', 'Planted fault on virtual day 170.666667', 'ventd-aged stopped', 'ventd-aged is back',
      'Watchdog down', 'Watchdog up again',
    ])
    const steps = benchSteps(watchdogBench)
    expect(steps.at(-1)?.through).toBe(watchdogBench.events.length - 1)
    expect(steps[3].detail).toBe('New PID 22392864. Restarts 1. ventd-rt still PID 22147102, restarts 0.')
    // Only a bench whose own checks tested the watchdog says the stop was on purpose.
    expect(steps[4].detail).toContain('on purpose')
    const untested = { ...watchdogBench, checks: undefined }
    expect(benchSteps(untested)[4].detail).toBe('The bridge saw no fresh beat.')
  })

  it('requires both copies alive with zero restarts before the first change', () => {
    for (const end of [1, 2]) {
      const partial = index()
      partial.benches[0].frames.length = end
      expect(() => readBenches(partial)).toThrow('both copies')
      expect(() => benchSteps({ ...fkey, events: fkey.events.slice(0, end) })).toThrow('both copies')
    }
    const startedLate = index()
    startedLate.benches[0].frames[2].data.restarts = 1
    expect(() => readBenches(startedLate)).toThrow('both copies')
  })

  it.each([5, 6])('does not credit a fault moved to frame %i after the stop', (position) => {
    const events = [...fkey.events]
    const [fault] = events.splice(4, 1)
    expect(fault.type).toBe('fault')
    events.splice(position, 0, fault)
    const late = { ...fkey, events }
    expect(showsRestart(benchStory(late))).toBe(false)
    expect(benchSteps(late).map((step) => step.title).join(' ')).not.toContain('is back')
  })

  it('does not claim a restart the frames do not show', () => {
    const cut = { ...watchdogBench, events: watchdogBench.events.filter((event) => !(event.type === 'twin' && event.restarts > 0)) }
    expect(showsRestart(benchStory(cut))).toBe(false)
    const rt = watchdogBench.events.find((event) => event.type === 'twin' && event.twin === 'rt')
    if (rt?.type !== 'twin') throw new Error('The bench has no real-time frame')
    // A second real-time frame with another PID means that copy restarted too: the claim no longer holds.
    const moved = { ...watchdogBench, events: [...watchdogBench.events, { ...rt, pid: 1, restarts: 1 }] }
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

describe('the F-key bench, the default replay', () => {
  it.each([['defect', 'wrap'], ['twin', 'rt']])('rejects a fault with a mismatched %s before publishing', (key, value) => {
    const result = execFileSync('python3', ['-B', '-c', `
import json, sys
from web.site.scripts.bench_evidence import ROOT, CONFIG, aged_runs, read_frames
entry = next(b for b in json.loads(CONFIG.read_text())["benches"] if b["id"] == sys.argv[1])
folder = ROOT / entry["dir"]
receipt = next(r for r in json.loads((ROOT / entry["receipts"]).read_text())["runs"] if r["run_id"] == entry["id"])
frames = read_frames(folder / "frames.jsonl")
next(f for f in frames if f["event"] == "fault")["data"][sys.argv[2]] = sys.argv[3]
try:
    aged_runs(folder, ROOT, receipt, frames)
except ValueError as error:
    print(error)
`, fkey.id, key, value], { cwd: new URL('../../../', import.meta.url), encoding: 'utf8' })
    expect(result).toContain('fault must match the aged run')
  })

  it('describes the request without a browser claim when the bench sent it', () => {
    const data = index()
    const press = data.benches[0].fkey
    delete press.panel_source
    press.answer = null
    const step = benchSteps(readBenches(data)[0]).find((step) => step.kind === 'press')
    expect(step?.title).toContain('Fixed build requested')
    expect(step?.detail).not.toContain('live panel')
  })

  it('carries the recorded press and both aged runs, read from the bench records', () => {
    expect(fkey.title).toBe('F key, then the fixed build to virtual day 3,652')
    expect(fkey.fkey).toEqual({
      source: 'evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/fkey.json',
      panelSource: 'evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/browser/answers.json',
      status: 200, virtualDay: '25.534722',
      answer: "Requested at virtual day 25.534722. The aged copy's next start runs the fixed build.", refused: 4,
    })
    expect(fkey.agedRuns?.map((run) => [run.build, run.exeSha256, run.pid, run.outcome, run.exit, run.endDay, run.horizonDay])).toEqual([
      ['faulty', '874e24e4a154', 11059230, 'FAIL_DETECTED', 3, '170.666667', null],
      ['fixed', 'bef66bcd220d', 11280414, 'NO_FAILURE', 0, '3652.000000', 3652],
    ])
    expect(fkey.agedRuns?.[0].eventSha256).toBe('b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb')
    expect(fkey.agedRuns?.[1].eventSha256).toBe('357f1adaebf26de8c14e5acaa889ba03ce96ec3f60ad527c10cf36e85c51e613')
    expect(fkey.checks).toMatchObject({ passed: 39, total: 39, source: 'evidence/fkey-panel/runs.json' })
  })

  it('puts the run\'s own event hash and forecast on the fault', () => {
    const story = benchStory(fkey)
    expect(story.fault && virtualDay(story.fault)).toBe('170.666667')
    expect(story.fault?.receipt_sha256).toBe(fkey.agedRuns?.[0].eventSha256)
    expect(story.fault?.forecast_interval).toEqual([170.666667, 170.666667])
    expect(faultHashRow(story.fault as Fault, true)).toEqual({ label: 'Event SHA-256', value: 'b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb' })
    expect(story.rt).toEqual({ pid: 10948629, restarts: 0, steady: true })
    expect(story.aged?.newBinary).toBe(true)
    expect(showsRestart(story)).toBe(true)
  })

  it('walks the press, the fault, the restart on the fixed build and the horizon in recorded order', () => {
    const steps = benchSteps(fkey)
    expect(steps.map((step) => step.title)).toEqual([
      'Both copies alive', 'F pressed on virtual day 25.534722', 'Planted fault on virtual day 170.666667',
      'ventd-aged stopped', 'ventd-aged is back on the fixed build', 'Watchdog down', 'Watchdog up again',
      'Fixed build reached virtual day 3,652',
    ])
    expect(steps.map((step) => step.kind)).toEqual([undefined, 'press', undefined, undefined, 'restart', undefined, undefined, 'horizon'])
    // The press adds no frame: it sits between the frames it was recorded between.
    expect(steps[1].through).toBe(steps[0].through)
    expect(steps[1].detail).toBe("In the live panel, before the fault. warpd recorded it: the aged copy's next start runs the fixed build.")
    expect(steps[4].detail).toBe('New PID 11280414. Restarts 1. SHA-256 prefix bef66bcd220d, was 874e24e4a154.')
    expect(steps[7]).toMatchObject({ tone: 'ok', through: fkey.events.length - 1,
      detail: 'NO_FAILURE, exit 0. Its run is over, so the bridge shows it STOPPED. ventd-rt still PID 10948629, restarts 0.' })
  })

  it('tells no F press, no fixed build and no horizon that the records do not hold', () => {
    const plain = { ...fkey, fkey: undefined, agedRuns: undefined }
    const titles = benchSteps(plain).map((step) => step.title)
    expect(titles).not.toContain('F pressed on virtual day 25.534722')
    expect(titles).toContain('ventd-aged is back')
    expect(titles.at(-1)).toBe('ventd-aged stopped')
    // A run record that names another binary than the frame shows: no "fixed build" claim.
    const runs = fkey.agedRuns?.map((run) => run.build === 'fixed' ? { ...run, exeSha256: '000000000000' } : run)
    const wrong = { ...fkey, agedRuns: runs }
    expect(benchSteps(wrong).map((step) => step.title)).toContain('ventd-aged is back')
    // A fixed run whose log does not end at its horizon gets no success step.
    const unfinished = { ...fkey, agedRuns: fkey.agedRuns?.map((run) => ({ ...run, outcome: 'FAIL_DETECTED' as const, horizonDay: null })) }
    expect(benchSteps(unfinished).at(-1)?.title).toBe('ventd-aged stopped')
  })

  it('refuses an F-key entry whose added facts break their shape', () => {
    const noDay = index()
    noDay.benches[0].fkey.virtual_day = 'soon'
    expect(() => readBenches(noDay)).toThrow('F press')
    const badRun = index()
    badRun.benches[0].aged_runs[1].event_sha256 = 'x'
    expect(() => readBenches(badRun)).toThrow('aged run')
    const lonely = index()
    delete lonely.benches[0].aged_runs
    expect(() => readBenches(lonely)).toThrow('aged run')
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
