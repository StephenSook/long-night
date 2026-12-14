import { errorMessage, evidencePath } from './evidence'
import { parseEvent, type Fault, type PanelEvent, type Twin } from './panel-protocol'

/** A text file the bench saved beside its frames, such as slm.log. */
export interface BenchRecord {
  name: string
  source: string
  text: string
}
/** The recorded F press of an F-key bench, read from fkey.json and the panel's browser/answers.json. */
export interface FKeyPress {
  source: string
  panelSource?: string
  status: number
  /** The virtual day warpd recorded the request, as warpd wrote it. */
  virtualDay: string
  /** The live panel's own words for the bridge's answer, when the panel's record exists. */
  answer?: string
  /** Planted presses the bench sent to be refused. */
  refused: number
}

export function panelPressed(press: FKeyPress): boolean {
  return Boolean(press.answer?.trim() && press.source.endsWith('/fkey.json') &&
    press.panelSource === press.source.replace(/fkey\.json$/, 'browser/answers.json'))
}

/** How one aged run ended, read from its own log and the bench's build, start and exit records. */
export interface AgedRun {
  runId: string
  log: string
  build: 'faulty' | 'fixed'
  binary: string
  exeSha256: string
  pid: number
  exit: number
  outcome: 'FAIL_DETECTED' | 'NO_FAILURE'
  events: number
  eventSha256: string
  endDay: string
  horizonDay: number | null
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
  /** Only on an F-key bench (web/site/scripts/bench_evidence.py, profile "fkey"). */
  fkey?: FKeyPress
  agedRuns?: AgedRun[]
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
const hex = (value: unknown, length: number): value is string => typeof value === 'string' && new RegExp(`^[0-9a-f]{${length}}$`).test(value)
const evidenceFile = (value: unknown): value is string =>
  typeof value === 'string' && /^evidence\/[A-Za-z0-9_./-]+$/.test(value) && !value.includes('..')
const count = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value >= 0

function readPress(value: unknown): FKeyPress {
  requireThat(isObject(value) && evidenceFile(value.source) && (value.panel_source === undefined || evidenceFile(value.panel_source)) &&
    value.status === 200 && typeof value.virtual_day === 'string' && /^[0-9]+\.[0-9]{6}$/.test(value.virtual_day) &&
    (value.answer === null || typeof value.answer === 'string') && count(value.refused), 'Invalid F press record')
  const press: FKeyPress = { source: value.source, status: value.status, virtualDay: value.virtual_day, refused: value.refused }
  if (typeof value.panel_source === 'string') press.panelSource = value.panel_source
  if (typeof value.answer === 'string') press.answer = value.answer
  return press
}

function readRun(value: unknown): AgedRun {
  requireThat(isObject(value) && typeof value.run_id === 'string' && evidenceFile(value.log) &&
    (value.build === 'faulty' || value.build === 'fixed') && typeof value.binary === 'string' && hex(value.exe_sha256, 12) &&
    count(value.pid) && value.pid > 0 && count(value.exit) && (value.outcome === 'FAIL_DETECTED' || value.outcome === 'NO_FAILURE') &&
    count(value.events) && hex(value.event_sha256, 64) && typeof value.end_day === 'string' && /^[0-9]+\.[0-9]{6}$/.test(value.end_day) &&
    (value.horizon_day === null || count(value.horizon_day)), 'Invalid aged run record')
  return { runId: value.run_id, log: value.log, build: value.build, binary: value.binary, exeSha256: value.exe_sha256,
    pid: value.pid, exit: value.exit, outcome: value.outcome, events: value.events, eventSha256: value.event_sha256,
    endDay: value.end_day, horizonDay: value.horizon_day }
}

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
    openingEnd(events)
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
    // The press and the aged runs come together: one without the other tells half a story.
    if (value.fkey !== undefined || value.aged_runs !== undefined) {
      requireThat(Array.isArray(value.aged_runs) && value.aged_runs.length > 0, 'An F-key bench needs its aged run records')
      bench.fkey = readPress(value.fkey)
      bench.agedRuns = value.aged_runs.map(readRun)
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
    } else if (event.state === 'STOPPED' && story.fault?.twin === 'aged' &&
      event.restarts === story.aged.before.restarts && (event.pid === null || event.pid === story.aged.before.pid)) {
      story.aged.stopped = true
    } else if (event.state === 'ALIVE' && story.aged.stopped && event.restarts > story.aged.before.restarts) {
      story.aged.after = event
      story.aged.newPid = story.aged.before.pid !== null && event.pid !== null && event.pid !== story.aged.before.pid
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
  /** Steps an F-key bench adds from its records, for the panel to draw. */
  kind?: 'press' | 'restart' | 'horizon'
}

/** The aged run a twin frame belongs to, matched by PID. */
export function agedRun(bench: Bench, pid: number | null): AgedRun | undefined {
  return pid === null ? undefined : bench.agedRuns?.find((run) => run.pid === pid)
}

/** The run a STOPPED frame ends, when that run's own log reached its horizon. */
export function horizonRun(bench: Bench, event: PanelEvent): AgedRun | undefined {
  if (event.type !== 'twin' || event.twin !== 'aged' || event.state !== 'STOPPED') return undefined
  const run = agedRun(bench, event.pid)
  return run?.outcome === 'NO_FAILURE' && run.exit === 0 && run.horizonDay !== null && run.exeSha256 === event.exe_sha256 ? run : undefined
}

/** The fixed build, when an ALIVE frame is the aged copy back on the binary its run record names as fixed. */
export function fixedRestart(bench: Bench, event: PanelEvent): AgedRun | undefined {
  if (event.type !== 'twin' || event.twin !== 'aged' || event.state !== 'ALIVE') return undefined
  const run = agedRun(bench, event.pid)
  return run?.build === 'fixed' && run.exeSha256 === event.exe_sha256 ? run : undefined
}

function openingEnd(events: PanelEvent[]): number {
  const alive = new Set<string>()
  // The opening step takes every frame up to the first change: the fault, a stop, or the watchdog going down.
  let index = 0
  while (index + 1 < events.length) {
    const next = events[index + 1]
    const opening = (next.type === 'twin' && next.state === 'ALIVE' && next.restarts === 0) ||
      (next.type === 'watchdog' && next.state === 'UP' && !events.slice(0, index + 1).some((event) => event.type === 'watchdog'))
    if (!opening) break
    if (next.type === 'twin') alive.add(next.twin)
    index++
  }
  requireThat(alive.has('rt') && alive.has('aged'), 'A bench must show both copies alive with zero restarts')
  return index
}

export function benchSteps(bench: Bench): BenchStep[] {
  const steps: BenchStep[] = []
  const story = benchStory(bench)
  const watchdogTested = bench.checks?.names.some((name) => /lnwatch stopped the watchdog went DOWN/.test(name)) ?? false
  let index = openingEnd(bench.events)
  const rtPid = story.rt?.pid ?? 'unavailable'
  const agedPid = story.aged?.before.pid ?? 'unavailable'
  steps.push({ through: index, tone: 'ok', title: 'Both copies alive',
    detail: `ventd-rt PID ${rtPid}. ventd-aged PID ${agedPid}. Restarts 0 and 0.` })
  const rt = story.rt?.steady ? ` ventd-rt still PID ${rtPid}, restarts ${story.rt.restarts}.` : ''
  // The F press is no frame. warpd recorded it before the fault, so it sits just before the fault's step.
  const press = bench.fkey
  let pressTold = false
  for (index += 1; index < bench.events.length; index++) {
    const event = bench.events[index]
    if (event.type === 'fault' && press && !pressTold) {
      pressTold = true
      const panel = panelPressed(press)
      steps.push({ through: index - 1, tone: 'ok', kind: 'press',
        title: `${panel ? 'F pressed' : 'Fixed build requested'} on virtual day ${press.virtualDay}`,
        detail: panel ? "In the live panel, before the fault. warpd recorded it: the aged copy's next start runs the fixed build." :
          "warpd recorded the request before the fault. The aged copy's next start runs the fixed build." })
    }
    const restarted = story.aged?.after === event && story.aged.newPid
    const fixed = restarted && fixedRestart(bench, event)
    const horizon = horizonRun(bench, event)
    if (event.type === 'fault') {
      steps.push({ through: index, tone: 'alarm', title: `Planted fault on virtual day ${virtualDay(event)}`,
        detail: `${event.defect === 'table' ? 'The alarm table is full' : 'The counter wrapped'} in ventd-${event.twin}.` })
    } else if (horizon?.horizonDay != null) {
      steps.push({ through: index, tone: 'ok', kind: 'horizon',
        title: `Fixed build reached virtual day ${horizon.horizonDay.toLocaleString('en-US')}`,
        detail: `${horizon.outcome}, exit ${horizon.exit}. Its run is over, so the bridge shows it STOPPED.${rt}` })
    } else if (event.type === 'twin' && event.state === 'STOPPED') {
      steps.push({ through: index, tone: 'alarm', title: `ventd-${event.twin} stopped`,
        detail: event.twin === 'aged' ? 'Its breaths stop. ventd-rt keeps going.' : 'Its breaths stop.' })
    } else if (fixed && story.aged?.before.exe_sha256 && story.aged.before.exe_sha256 !== fixed.exeSha256) {
      steps.push({ through: index, tone: 'ok', kind: 'restart', title: 'ventd-aged is back on the fixed build',
        detail: `New PID ${fixed.pid}. Restarts ${event.type === 'twin' ? event.restarts : ''}. SHA-256 prefix ${fixed.exeSha256}, was ${story.aged.before.exe_sha256}.` })
    } else if (event.type === 'twin' && event.state === 'ALIVE' && !restarted) {
      steps.push({ through: index, tone: 'plain', title: `ventd-${event.twin} alive`,
        detail: `PID ${event.pid ?? 'unavailable'}. Restarts ${event.restarts}.` })
    } else if (event.type === 'twin' && event.state === 'ALIVE') {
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
