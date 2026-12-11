import { errorMessage, evidencePath } from './evidence'
import { parseEvent, type Fault, type PanelEvent, type Twin } from './panel-protocol'

/** A text file the bench saved beside its frames, such as slm.log. */
export interface BenchRecord {
  name: string
  source: string
  text: string
}
export interface Bench {
  id: string
  title: string
  /** Where the frames live in the repository. */
  source: string
  framesSha256: string
  /** State frames exactly as the bridge sent them: hello, twin, fault, watchdog. */
  events: PanelEvent[]
  records: BenchRecord[]
  checks?: { source: string; passed: number; total: number; names: string[] }
}

/** What a bench recorded, in the words the panel and Home show. */
export interface BenchStory {
  rt?: { pid: number | null; restarts: number; steady: boolean }
  aged?: {
    before: Twin
    stopped: boolean
    /** Set when the aged copy came back ALIVE with a higher restart count. */
    after?: Twin
    newPid: boolean
    newBinary: boolean
  }
  fault?: Fault
  watchdog: ('UP' | 'DOWN')[]
}

function requireThat(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}
const isObject = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
const stateKinds = new Set(['hello', 'twin', 'fault', 'watchdog'])

export function readBenches(index: unknown): Bench[] {
  requireThat(isObject(index) && index.format === 'longnight-site-bench/1' && Array.isArray(index.benches) &&
    index.benches.length > 0, 'Invalid bench index')
  return index.benches.map((value: unknown): Bench => {
    requireThat(isObject(value) && typeof value.id === 'string' && typeof value.title === 'string' &&
      typeof value.source === 'string' && /^evidence\/[A-Za-z0-9_./-]+\/frames\.jsonl$/.test(value.source) &&
      !value.source.includes('..') && typeof value.frames_sha256 === 'string' && Array.isArray(value.frames) &&
      Array.isArray(value.records), 'Invalid bench entry')
    const events = value.frames.map((frame: unknown) => {
      requireThat(isObject(frame) && typeof frame.event === 'string' && stateKinds.has(frame.event) &&
        isObject(frame.data), 'A bench replay holds state frames only')
      // The same parser as the live stream, so a recorded frame is held to the live protocol.
      return parseEvent(frame.event, JSON.stringify(frame.data))
    })
    requireThat(events[0]?.type === 'hello' && events.filter((event) => event.type === 'hello').length === 1,
      'A bench replay starts with one hello')
    requireThat(/^QNX /.test(events[0].guest_uname), 'The bench frames do not name a QNX guest')
    const records = value.records.map((record: unknown): BenchRecord => {
      requireThat(isObject(record) && typeof record.name === 'string' && typeof record.source === 'string' &&
        typeof record.text === 'string', 'Invalid bench record')
      return { name: record.name, source: record.source, text: record.text }
    })
    const bench: Bench = { id: value.id, title: value.title, source: value.source,
      framesSha256: value.frames_sha256, events, records }
    if (isObject(value.checks) && Array.isArray(value.checks.list) && typeof value.checks.source === 'string') {
      const list = value.checks.list.filter((check): check is { name: string; pass: boolean } =>
        isObject(check) && typeof check.name === 'string' && typeof check.pass === 'boolean')
      bench.checks = { source: value.checks.source, total: list.length,
        passed: list.filter((check) => check.pass).length,
        names: list.filter((check) => check.pass).map((check) => check.name) }
    }
    return bench
  })
}

export async function loadBenches(fetcher: (path: string, options: RequestInit) => Promise<Response> = fetch,
  signal: AbortSignal = AbortSignal.timeout(15_000)): Promise<Bench[]> {
  const response = await fetcher(`${evidencePath}bench/index.json`, { signal })
  requireThat(response.ok, `Could not load the bench frames (HTTP ${response.status})`)
  try {
    return readBenches(await response.json())
  } catch (error) {
    throw new Error(`Bench frames unreadable. ${errorMessage(error)}`, { cause: error })
  }
}

export function benchStory(bench: Bench): BenchStory {
  const story: BenchStory = { watchdog: [] }
  for (const event of bench.events) {
    if (event.type === 'watchdog') story.watchdog.push(event.state)
    if (event.type === 'fault' && !story.fault) story.fault = event
    if (event.type !== 'twin') continue
    if (event.twin === 'rt') {
      story.rt = story.rt ?
        { ...story.rt, steady: story.rt.steady && event.state === 'ALIVE' && event.pid === story.rt.pid &&
          event.restarts === story.rt.restarts } :
        { pid: event.pid, restarts: event.restarts, steady: event.state === 'ALIVE' }
      continue
    }
    if (!story.aged) {
      if (event.state === 'ALIVE') story.aged = { before: event, stopped: false, newPid: false, newBinary: false }
    } else if (event.state === 'STOPPED') {
      story.aged.stopped = true
    } else if (event.state === 'ALIVE' && story.aged.stopped && event.restarts > story.aged.before.restarts) {
      story.aged.after = event
      story.aged.newPid = event.pid !== null && event.pid !== story.aged.before.pid
      story.aged.newBinary = event.exe_sha256 !== null && event.exe_sha256 !== story.aged.before.exe_sha256
    }
  }
  return story
}

/** True when the bench shows the whole twin claim: fault, stop, restart with a new PID, real-time copy untouched. */
export function showsRestart(story: BenchStory): boolean {
  return Boolean(story.fault && story.aged?.after && story.aged.newPid && story.rt?.steady)
}

export const virtualDay = (fault: Fault) => fault.virtual_day.toFixed(6)

/** One line per step of a replay, in the order the frames were recorded. */
export interface BenchStep {
  /** Index of the last frame this step applies. */
  through: number
  title: string
  detail: string
  tone: 'ok' | 'alarm' | 'plain'
}

export function benchSteps(bench: Bench): BenchStep[] {
  const steps: BenchStep[] = []
  const story = benchStory(bench)
  const watchdogTested = bench.checks?.names.some((name) => /lnwatch stopped the watchdog went DOWN/.test(name)) ?? false
  // The opening step takes every frame up to the first change: the fault, a stop, or the watchdog going down.
  let index = 0
  while (index + 1 < bench.events.length) {
    const next = bench.events[index + 1]
    const opening = (next.type === 'twin' && next.state === 'ALIVE' && next.restarts === 0) ||
      (next.type === 'watchdog' && next.state === 'UP' && !bench.events.slice(0, index + 1).some((event) => event.type === 'watchdog'))
    if (!opening) break
    index++
  }
  const rtPid = story.rt?.pid ?? 'unavailable'
  const agedPid = story.aged?.before.pid ?? 'unavailable'
  steps.push({ through: index, tone: 'ok', title: 'Both copies alive',
    detail: `ventd-rt PID ${rtPid}. ventd-aged PID ${agedPid}. Restarts 0 and 0.` })
  for (index += 1; index < bench.events.length; index++) {
    const event = bench.events[index]
    if (event.type === 'fault') {
      steps.push({ through: index, tone: 'alarm', title: `Planted fault on virtual day ${virtualDay(event)}`,
        detail: `${event.defect === 'table' ? 'The alarm table is full' : 'The counter wrapped'} in ventd-${event.twin}.` })
    } else if (event.type === 'twin' && event.state === 'STOPPED') {
      steps.push({ through: index, tone: 'alarm', title: `ventd-${event.twin} stopped`,
        detail: event.twin === 'aged' ? 'Its breaths stop. ventd-rt keeps going.' : 'Its breaths stop.' })
    } else if (event.type === 'twin' && event.state === 'ALIVE') {
      const rt = story.rt?.steady ? ` ventd-rt still PID ${rtPid}, restarts ${story.rt.restarts}.` : ''
      steps.push({ through: index, tone: 'ok', title: `ventd-${event.twin} is back`,
        detail: `New PID ${event.pid ?? 'unavailable'}. Restarts ${event.restarts}.${rt}` })
    } else if (event.type === 'twin') {
      steps.push({ through: index, tone: 'plain', title: `ventd-${event.twin} restarting`, detail: '' })
    } else if (event.type === 'watchdog') {
      steps.push(event.state === 'DOWN' ?
        { through: index, tone: 'alarm', title: 'Watchdog down',
          detail: watchdogTested ? 'The bench stopped lnwatch on purpose to test the banner.' : 'The bridge saw no fresh beat.' } :
        { through: index, tone: 'ok', title: 'Watchdog up again',
          detail: watchdogTested ? 'The bench let lnwatch run again.' : 'The bridge saw a fresh beat.' })
    }
  }
  return steps
}
