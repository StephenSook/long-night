import { canonicalEvent, parseLine } from './canonical'
import prereg from './prereg.json'

export const dayNs = BigInt(prereg.dayNs)
export type RunCase = 'table' | 'wrap' | 'none'
export type Outcome = 'FAIL_DETECTED' | 'NO_FAILURE' | 'VOID'
export type Source = 'reference-model' | 'qnx-guest'
export interface RunEvent {
  vns: bigint
  kind: string
  detail: Record<string, unknown>
}
export interface Run {
  id: string
  case: RunCase
  scenario: string
  guest: string
  outcome: Outcome
  failure: bigint | null
  last: bigint
  digest: string
  events: RunEvent[]
}
export interface Entry {
  file: string
  source: Source
  replay: boolean
}
export type Loaded =
  | { entry: Entry; run: Run; error?: never }
  | { entry: Entry; run?: never; error: string }

const headerKeys = 'type format run_id case scenario seed code_sha prereg_sha guest_uname qemu_cmd started_utc'
const eventKeys = 'type seq vns member tid kind detail'
const footerKeys = 'type outcome failure_vns events normalized_sha256'
const gitSha = /^[0-9a-f]{40}(?:[0-9a-f]{24})?$/
const utc = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|\+00:00)$/

function requireThat(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}
function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}
function exactKeys(record: Record<string, unknown>, keys: string): boolean {
  const expected = keys.split(' ')
  return Object.keys(record).length === expected.length && expected.every((key) => Object.hasOwn(record, key))
}
function nonempty(value: unknown): value is string {
  return typeof value === 'string' && Boolean(value.trim())
}
function uint(value: unknown): value is bigint {
  return typeof value === 'bigint' && value >= 0n
}
function timestamp(value: unknown): boolean {
  if (typeof value !== 'string') return false
  const parts = utc.exec(value)
  if (!parts) return false
  const [year, month, day, hour, minute, second] = parts.slice(1).map(Number)
  const date = new Date(0)
  date.setUTCFullYear(year, month - 1, day)
  return year > 0 && date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day && hour < 24 && minute < 60 && second < 60
}
function readRecord(line: string): Record<string, unknown> {
  const record = parseLine(line)
  requireThat(object(record), 'Expected a JSON object')
  return record
}
export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export async function readRun(input: string): Promise<Run> {
  const lines = input.split(/\r\n|\n|\r/)
  if (lines.at(-1) === '') lines.pop()
  requireThat(lines.length >= 2, 'Missing header or result footer')
  const header = readRecord(lines[0])
  requireThat(exactKeys(header, headerKeys) && header.type === 'header', 'Invalid header fields')
  requireThat(header.format === 'longnight-evidence/1', 'Unsupported evidence format')
  requireThat(nonempty(header.run_id) && nonempty(header.scenario) && nonempty(header.guest_uname), 'Invalid header identity')
  const kind = header.case === 'fixed' ? 'none' : header.case
  requireThat(kind === 'table' || kind === 'wrap' || kind === 'none', 'Unknown case')
  requireThat(uint(header.seed) && header.seed < 2n ** 64n, 'Invalid seed')
  for (const sha of [header.code_sha, header.prereg_sha]) {
    requireThat(typeof sha === 'string' && gitSha.test(sha), 'Invalid Git SHA')
  }
  const cmd = header.qemu_cmd
  requireThat(nonempty(cmd) || (Array.isArray(cmd) && nonempty(cmd[0]) &&
    cmd.every((arg) => typeof arg === 'string')), 'Invalid command')
  requireThat(timestamp(header.started_utc), 'Invalid UTC timestamp')

  const events: RunEvent[] = []
  const canonical: string[] = []
  let previousSeq = -1n
  let last = -1n
  let firstFailure: bigint | null = null
  let sawVoid = false
  for (let index = 1; index < lines.length - 1; index++) {
    try {
      const record = readRecord(lines[index])
      requireThat(exactKeys(record, eventKeys) && record.type === 'event', 'Invalid event fields')
      const { seq, vns, member, tid, detail, kind } = record
      requireThat(uint(seq) && uint(vns) && uint(member) && uint(tid), 'Invalid event coordinates')
      requireThat(seq > previousSeq && vns >= last, 'Event order is invalid')
      requireThat(nonempty(kind) && object(detail), 'Invalid event kind or detail')
      if (kind === 'table_used') {
        requireThat(uint(detail.used) && uint(detail.capacity) &&
          detail.capacity > 0n && detail.used <= detail.capacity, 'Invalid table occupancy')
      }
      if (kind === 'fail') {
        requireThat(nonempty(detail.reason), 'Failure needs a reason')
        firstFailure ??= vns
      }
      sawVoid ||= kind === 'void'
      events.push({ vns, kind, detail })
      canonical.push(canonicalEvent(record))
      previousSeq = seq
      last = vns
    } catch (error) {
      throw new Error(`Line ${index + 1}: ${errorMessage(error)}`, { cause: error })
    }
  }

  const footer = readRecord(lines[lines.length - 1])
  requireThat(exactKeys(footer, footerKeys) && footer.type === 'result', 'Invalid result footer')
  const outcome = footer.outcome
  requireThat(outcome === 'FAIL_DETECTED' || outcome === 'NO_FAILURE' || outcome === 'VOID', 'Invalid result outcome')
  requireThat(footer.events === BigInt(events.length), 'Event count mismatch')
  const failure = footer.failure_vns
  if (outcome === 'FAIL_DETECTED') {
    requireThat(uint(failure) && failure === firstFailure, 'Failure time must match the first fail event')
  } else {
    requireThat(failure === null, 'Expected a null failure time')
  }
  requireThat(outcome !== 'NO_FAILURE' || firstFailure === null, 'NO_FAILURE has a fail event')
  requireThat(!sawVoid || outcome === 'VOID', 'Void event requires a VOID result')
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(canonical.join('\n')))
  const digest = Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, '0')).join('')
  requireThat(digest === footer.normalized_sha256, 'normalized_sha256 mismatch')
  return { id: header.run_id, case: kind, scenario: header.scenario, guest: header.guest_uname,
    outcome, failure, last, digest, events }
}

export function passesWindow(run: Run): boolean {
  if (run.outcome === 'VOID') return false
  if (run.case === 'none') return (run.failure ?? run.last) >= BigInt(prereg.fixedDays) * dayNs
  const [min, max] = prereg.windowsInThousandths[run.case]
  return run.failure !== null && run.failure * 1000n >= BigInt(min) * dayNs &&
    run.failure * 1000n <= BigInt(max) * dayNs
}

export function sourceLabel(source: Source): string {
  return source === 'reference-model' ? 'REFERENCE MODEL, not a QNX run' : 'QNX GUEST LOG'
}

/** Home replays a recorded log. The label says so, then says where the log came from. */
export function replayLabel(source: Source): string {
  return `REPLAY · ${sourceLabel(source)}`
}

export const evidencePath = '/evidence/'
export function evidenceAnchor(entry: Entry): string {
  return `log-${entry.file.replace(/\.jsonl$/, '')}`
}
export function formatDay(vns: bigint, places = 2): string {
  const scale = 10n ** BigInt(places)
  const scaled = (vns * scale + dayNs / 2n) / dayNs
  return `${scaled / scale}.${String(scaled % scale).padStart(places, '0')}`
}

export function preregRule(kind: RunCase): string {
  if (kind === 'none') return `No failure before day ${prereg.fixedDays.toLocaleString('en-US')}`
  const [min, max] = prereg.windowsInThousandths[kind]
  return `Failure from day ${(min / 1000).toFixed(3)} to ${(max / 1000).toFixed(3)}`
}

export async function loadEvidence(
  onTransfer: (success: boolean) => void = () => {},
  fetcher: (path: string, options: RequestInit) => Promise<Response> = fetch,
): Promise<Loaded[]> {
  const signal = AbortSignal.timeout(15_000)
  async function read(path: string) {
    const response = await fetcher(evidencePath + path, { signal })
    requireThat(response.ok, `Could not load ${path} (HTTP ${response.status})`)
    return new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(await response.arrayBuffer())
  }
  const manifest: unknown = JSON.parse(await read('manifest.json'))
  requireThat(Array.isArray(manifest) && manifest.length > 0, 'No evidence logs listed')
  const files = new Set<string>()
  const entries = manifest.map((value): Entry => {
    requireThat(object(value) && typeof value.file === 'string' &&
      /^[a-z0-9][a-z0-9_-]*\.jsonl$/.test(value.file) &&
      (value.source === 'reference-model' || value.source === 'qnx-guest') &&
      typeof value.replay === 'boolean', 'Invalid evidence manifest entry')
    requireThat(!files.has(value.file), 'Duplicate evidence file')
    files.add(value.file)
    return { file: value.file, source: value.source, replay: value.replay }
  })
  const downloads = await Promise.allSettled(entries.map((entry) => read(entry.file)))
  onTransfer(downloads.every((result) => result.status === 'fulfilled'))
  const loaded: Loaded[] = await Promise.all(entries.map(async (entry, index) => {
    try {
      const download = downloads[index]
      if (download.status === 'rejected') throw download.reason
      const run = await readRun(download.value)
      requireThat(entry.source === 'reference-model' ? run.guest === 'reference-model' :
        /^QNX(?:\s|$)/.test(run.guest), 'Log identity does not match manifest source')
      return { entry, run }
    } catch (error) {
      return { entry, error: errorMessage(error) }
    }
  }))
  const ids = new Set<string>()
  const duplicates = new Set<string>()
  for (const { run } of loaded) {
    if (!run) continue
    if (ids.has(run.id)) duplicates.add(run.id)
    ids.add(run.id)
  }
  return loaded.map((row) => row.run && duplicates.has(row.run.id) ?
    { entry: row.entry, error: 'Duplicate run ID' } : row)
}
