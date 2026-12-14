import { parseLine } from './canonical'

export type TwinName = 'rt' | 'aged'
export type TwinState = 'ALIVE' | 'STOPPED' | 'RESTARTING'
type ReplayMode = { mode?: 'REPLAY' }

export type Hello = ReplayMode & {
  type: 'hello'
  boot_id: string
  guest_uname: string
  source_file?: string
  source_kind?: 'reference-model' | 'qnx-guest-log'
}

export type Breath = ReplayMode & { type: 'breath'; seq: number; value: number } &
  ({ twin: 'rt'; real_ms: number } | { twin: 'aged'; virtual_ms: number })

export type Twin = ReplayMode & {
  type: 'twin'; twin: TwinName; state: TwinState; pid: number | null
  restarts: number; exe_sha256: string | null
}

export type Fault = ReplayMode & {
  type: 'fault'; twin: TwinName; defect: 'table' | 'wrap'; virtual_day: number
  receipt_sha256: string | null; forecast_interval?: [number, number]
}

const localHosts = new Set(['localhost', '127.0.0.1', '[::1]'])

/** A page served from the bench machine itself, the only place a live bench runs. */
export function onBenchMachine(hostname: string): boolean {
  return localHosts.has(hostname)
}

/**
 * The hash row on the fault card. Every source puts the run's normalized event hash in
 * receipt_sha256 (docs/PANEL-PROTOCOL.md): a replay from its log, a live bench from warpd's
 * result footer. A live bench sends the fault first with null and again with the hash once
 * warpd closes the run log, so a null there means not yet, never "Pending".
 */
export function faultHashRow(fault: Fault, recorded = false): { label: string; value: string } {
  if (fault.mode === 'REPLAY') return { label: 'Event SHA-256', value: fault.receipt_sha256 ?? 'Unavailable' }
  // Recorded bench frames are live frames played back: the row shows what that bench sent.
  if (recorded) return { label: 'Event SHA-256', value: fault.receipt_sha256 ?? 'None sent in this recorded bench' }
  return { label: 'Event SHA-256', value: fault.receipt_sha256 ?? 'Not sent yet. The bridge sends it once warpd closes the run log.' }
}

/**
 * Where the panel starts. A public page never calls a loopback address by itself: it
 * opens on the recorded bench. A page served from the bench machine tries the live
 * bridge first. `?live=1` and `?source=replay` override both.
 */
export function startMode(hostname: string, search: string): 'live' | 'replay' {
  const query = new URLSearchParams(search)
  if (query.get('source') === 'replay') return 'replay'
  if (query.get('live') === '1' || query.get('source') === 'live') return 'live'
  return localHosts.has(hostname) ? 'live' : 'replay'
}


/**
 * The guest's real date may sit beside a virtual day only on the bench machine itself:
 * in LIVE mode, on a page served from that machine. Replay mode and the deployed site
 * render no guest date at all.
 */
export function guestDateView(state: LinkState, hostname: string, guestDate: string | undefined):
  { show: false } | { show: true; text: string } {
  return state === 'LIVE' && localHosts.has(hostname) && guestDate ? { show: true, text: guestDate } : { show: false }
}

export type PanelEvent = Hello | Breath | Twin | Fault |
  (ReplayMode & ({ type: 'date'; guest_date: string } | { type: 'watchdog'; state: 'UP' | 'DOWN' } | { type: 'heartbeat' }))

function requireField(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}

function stringField(value: unknown): string {
  requireField(typeof value === 'string' && value.trim(), 'Expected nonempty text')
  return value
}

function numberField(value: unknown): number {
  requireField(typeof value === 'number' || typeof value === 'bigint', 'Expected number')
  const number = Number(value)
  requireField(Number.isFinite(number) && number >= 0, 'Expected a finite nonnegative number')
  return number
}

function integerField(value: unknown): number {
  const number = numberField(value)
  requireField(Number.isSafeInteger(number), 'Expected safe integer')
  return number
}

function hashField(value: unknown, pattern: RegExp) {
  if (value === null) return null
  requireField(typeof value === 'string' && pattern.test(value), 'Invalid SHA-256')
  return value
}

export function parseEvent(type: string, json: string): PanelEvent {
  const parsed = parseLine(json)
  requireField(parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed), 'Expected JSON object')
  const record = parsed as Record<string, unknown>
  requireField(numberField(record.v) === 1, 'Unsupported protocol version')
  const replay = Object.hasOwn(record, 'mode')
  requireField(!replay || record.mode === 'REPLAY', 'Invalid replay mode')
  const mode: ReplayMode = replay ? { mode: 'REPLAY' } : {}

  function fields(...names: string[]) {
    const expected = ['v', ...names]
    if (replay) expected.push('mode')
    requireField(Object.keys(record).length === expected.length &&
      expected.every((name) => Object.hasOwn(record, name)), 'Unexpected or missing fields')
  }

  function twinName() {
    const { twin } = record
    requireField(twin === 'rt' || twin === 'aged', 'Unknown twin')
    return twin
  }

  switch (type) {
    case 'hello': {
      fields('boot_id', 'guest_uname', ...(replay ? ['source_file', 'source_kind'] : []))
      const hello: Hello = { type, ...mode, boot_id: stringField(record.boot_id), guest_uname: stringField(record.guest_uname) }
      if (replay) {
        const { source_kind } = record
        requireField(source_kind === 'reference-model' || source_kind === 'qnx-guest-log', 'Unknown replay source')
        hello.source_file = stringField(record.source_file)
        hello.source_kind = source_kind
      }
      return hello
    }
    case 'breath': {
      const twin = twinName()
      fields('twin', 'seq', 'value', twin === 'aged' ? 'virtual_ms' : 'real_ms')
      const value = numberField(record.value)
      requireField(value <= 1, 'Breath value is out of range')
      const sample = { type, ...mode, seq: integerField(record.seq), value } as const
      return twin === 'aged' ? { ...sample, twin, virtual_ms: integerField(record.virtual_ms) } :
        { ...sample, twin, real_ms: integerField(record.real_ms) }
    }
    case 'twin': {
      fields('twin', 'state', 'pid', 'restarts', 'exe_sha256')
      const { state } = record
      requireField(state === 'ALIVE' || state === 'STOPPED' || state === 'RESTARTING', 'Unknown twin state')
      const pid = record.pid === null ? null : integerField(record.pid)
      requireField(pid !== 0, 'Invalid PID')
      return { type, ...mode, twin: twinName(), state, pid, restarts: integerField(record.restarts),
        exe_sha256: hashField(record.exe_sha256, /^[a-f0-9]{12}$/) }
    }
    case 'fault': {
      const forecast = Object.hasOwn(record, 'forecast_interval')
      fields('twin', 'defect', 'virtual_day', 'receipt_sha256', ...(forecast ? ['forecast_interval'] : []))
      const { defect } = record
      requireField(defect === 'table' || defect === 'wrap', 'Unknown planted defect')
      const fault: Fault = { type, ...mode, twin: twinName(), defect, virtual_day: numberField(record.virtual_day),
        receipt_sha256: hashField(record.receipt_sha256, /^[a-f0-9]{64}$/) }
      if (forecast) {
        const interval: unknown = record.forecast_interval
        requireField(Array.isArray(interval) && interval.length === 2, 'Invalid forecast interval')
        const lower = numberField(interval[0])
        const upper = numberField(interval[1])
        requireField(lower <= upper, 'Forecast bounds are out of order')
        fault.forecast_interval = [lower, upper]
      }
      return fault
    }
    case 'date':
      // The guest date is a real clock: shown live only, never in a replay
      // beside a virtual day.
      requireField(!replay, 'A replay carries no guest date')
      fields('guest_date')
      return { type, ...mode, guest_date: stringField(record.guest_date) }
    case 'watchdog': {
      fields('state')
      const { state } = record
      requireField(state === 'UP' || state === 'DOWN', 'Unknown watchdog state')
      return { type, ...mode, state }
    }
    case 'heartbeat':
      fields()
      return { type, ...mode }
    default:
      throw new Error('Unknown event type')
  }
}

function parseFrame(frame: string): PanelEvent | undefined {
  const entries = frame.split(/\r?\n/).filter((line) => line && !line.startsWith(':'))
  if (!entries.length) return undefined
  const [event, data] = entries
  requireField(entries.length === 2 && event.startsWith('event:') && data.startsWith('data:'), 'Malformed SSE frame')
  return parseEvent(event.slice(6).trim(), data.slice(5))
}

export type LinkState = 'CONNECTING' | 'LIVE' | 'REPLAY' | 'STREAM LOST' | 'STREAM ERROR'
const lostAfter = 1500
const frameLimit = 16 * 1024

export class PanelLink {
  state: LinkState = 'CONNECTING'
  private decoder = new TextDecoder('utf-8', { fatal: true })
  private buffer = ''
  private lastBytes: number
  private lastSeq = { rt: -1, aged: -1 }
  private alive: Partial<Record<TwinName, Twin>> = {}

  constructor(now: number) {
    this.lastBytes = now
  }

  get expiresAt() { return this.lastBytes + lostAfter }

  get ended() { return this.state === 'STREAM LOST' || this.state === 'STREAM ERROR' }

  expire(now: number) {
    if (!this.ended && now >= this.expiresAt) this.state = 'STREAM LOST'
  }

  fail() {
    if (!this.ended) this.state = 'STREAM ERROR'
  }

  receive(bytes: Uint8Array, now: number, apply: (event: PanelEvent) => void) {
    this.expire(now)
    if (this.ended || !bytes.length) return
    this.lastBytes = now
    try {
      this.buffer += this.decoder.decode(bytes, { stream: true })
      let start = 0
      for (const boundary of this.buffer.matchAll(/\r?\n\r?\n/g)) {
        const end = boundary.index
        const next = end + boundary[0].length
        const event = parseFrame(this.checkedFrame(this.buffer.slice(start, next)))
        start = next
        if (!event) continue
        if (event.type === 'hello') {
          requireField(this.state === 'CONNECTING', 'Duplicate hello')
          this.state = event.mode === 'REPLAY' ? 'REPLAY' : 'LIVE'
        } else {
          requireField(this.state !== 'CONNECTING', 'Expected hello first')
          requireField((this.state === 'REPLAY') === (event.mode === 'REPLAY'), 'Source changed within a connection')
        }
        if (event.type === 'twin' && event.state === 'ALIVE') {
          const previous = this.alive[event.twin]
          if (previous && (event.restarts > previous.restarts ||
            (previous.pid !== null && event.pid !== null && event.pid !== previous.pid))) {
            this.lastSeq[event.twin] = -1
          }
          this.alive[event.twin] = event.pid === null && previous ? { ...event, pid: previous.pid } : event
        } else if (event.type === 'breath') {
          requireField(event.seq > this.lastSeq[event.twin], 'Breath sequence out of order')
          this.lastSeq[event.twin] = event.seq
        }
        apply(event)
      }
      this.buffer = this.buffer.slice(start)
      this.checkedFrame(this.buffer)
    } catch {
      this.fail()
    }
  }

  private checkedFrame(frame: string) {
    requireField(frame.length <= frameLimit && new TextEncoder().encode(frame).length <= frameLimit, 'Frame too large')
    return frame
  }
}

export const defaultBridge = 'http://127.0.0.1:8091'

export function bridgeAddress(input: string): URL {
  const parts = /^https?:\/\/(\[[0-9a-f:]+\]|[a-z0-9.]+)(?::\d+)?\/?$/i.exec(input.trim())
  if (parts) {
    const url = new URL(input.trim())
    const host = parts[1].toLowerCase()
    const octets = host.split('.').map(Number)
    const [first, second] = octets
    const privateV4 = host === url.hostname && octets.length === 4 &&
      (first === 127 || first === 10 || (first === 172 && second >= 16 && second <= 31) ||
        (first === 192 && second === 168))
    const privateV6 = url.hostname === '[::1]' || /^\[f[cd][\da-f]{2}:/.test(url.hostname)
    if (host === 'localhost' || privateV4 || privateV6) return url
  }
  throw new Error('Use an HTTP or HTTPS loopback or private IP address.')
}
