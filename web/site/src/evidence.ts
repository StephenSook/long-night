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
  /** The header's started_utc, shown as a record of when the run was made and never used in any sum. */
  started: string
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
  /** Where the log lives in the repository, for the verify command. */
  repo: string
  /** A counted guest run's place in its case, such as run 2 of 5. */
  place?: { run: number; of: number }
}
export type Loaded =
  | { entry: Entry; run: Run; error?: never; text?: () => string }
  | { entry: Entry; run?: never; error: string; text?: never }
type RunHead = Pick<Run, 'id' | 'case' | 'scenario' | 'guest' | 'started'>
type RunBody = Pick<Run, 'outcome' | 'failure' | 'last' | 'digest' | 'events'>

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
  // Python str.strip also counts the four ASCII separators as whitespace.
  // eslint-disable-next-line no-control-regex
  return typeof value === 'string' && /[^\p{White_Space}\u001c-\u001f]/u.test(value)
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

function readHeader(line: string): RunHead {
  const header = readRecord(line)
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
  return { id: header.run_id, case: kind, scenario: header.scenario, guest: header.guest_uname,
    started: header.started_utc as string }
}

/** Reads the event lines and the result line. `lines` starts at the log's second line. */
async function readBody(lines: string[], counted = false): Promise<RunBody> {
  requireThat(lines.length >= 1, 'Missing header or result footer')
  const events: RunEvent[] = []
  const canonical: string[] = []
  let previousSeq = -1n
  let last = -1n
  let firstFailure: bigint | null = null
  let sawVoid = false
  let sawUncovered = false
  for (let index = 0; index < lines.length - 1; index++) {
    try {
      const record = readRecord(lines[index])
      requireThat(exactKeys(record, eventKeys) && record.type === 'event', 'Invalid event fields')
      const { seq, vns, member, tid, detail, kind } = record
      requireThat(uint(seq) && uint(vns) && uint(member) && uint(tid), 'Invalid event coordinates')
      requireThat(seq > previousSeq && vns >= last, 'Event order is invalid')
      requireThat(nonempty(kind) && object(detail), 'Invalid event kind or detail')
      const warpd = member === 0xffffffffn
      requireThat((kind === 'void' || kind === 'uncovered') === warpd,
        'The reserved kind and warpd member slot must go together')
      if (counted && !warpd) {
        requireThat(member === 0n, 'Unexpected member slots in a counted run')
        requireThat(tid === 0n, 'Unexpected thread indexes in a counted run')
      }
      if (kind === 'table_used') {
        requireThat(uint(detail.used) && uint(detail.capacity) &&
          detail.capacity > 0n && detail.used <= detail.capacity, 'Invalid table occupancy')
      }
      if (kind === 'fail') {
        requireThat(nonempty(detail.reason), 'Failure needs a reason')
        firstFailure ??= vns
      }
      sawVoid ||= kind === 'void'
      sawUncovered ||= kind === 'uncovered'
      events.push({ vns, kind, detail })
      canonical.push(canonicalEvent(record))
      previousSeq = seq
      last = vns
    } catch (error) {
      throw new Error(`Line ${index + 2}: ${errorMessage(error)}`, { cause: error })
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
  requireThat(!sawUncovered || outcome === 'VOID', 'An uncovered wait requires a VOID result')
  const digest = await sha256(new TextEncoder().encode(canonical.join('\n')))
  requireThat(digest === footer.normalized_sha256, 'normalized_sha256 mismatch')
  return { outcome, failure, last, digest, events }
}

async function sha256(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function splitLines(input: string): string[] {
  const lines = input.split(/\r\n|\n|\r/)
  if (lines.at(-1) === '') lines.pop()
  return lines
}

export async function readRun(input: string): Promise<Run> {
  const lines = splitLines(input)
  requireThat(lines.length >= 2, 'Missing header or result footer')
  return { ...readHeader(lines[0]), ...await readBody(lines.slice(1)) }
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
    return { file: value.file, source: value.source, replay: value.replay,
      repo: `web/site/public/evidence/${value.file}` }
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

export const guestCases: RunCase[] = ['table', 'wrap', 'none']
const packPath = 'counted-3/'
const packLog = /^evidence\/counted-3\/(table|wrap|none)\/([a-z0-9][A-Za-z0-9_-]*\.jsonl)$/
const sha = /^[0-9a-f]{64}$/

/**
 * Loads the counted QNX guest logs from the lossless pack (scripts/guest_evidence.py).
 * The five logs of a case share every line after the header, so the pack holds those
 * lines once. Each log is rebuilt as header + newline + body. A row passes only if the
 * rebuilt bytes have the SHA-256 on the runner's receipt and the normalized event hash
 * recomputes. The first run of each case is the one Home replays.
 */
export async function loadGuestPack(
  cases: RunCase[] = guestCases,
  onTransfer: (success: boolean) => void = () => {},
  fetcher: (path: string, options: RequestInit) => Promise<Response> = fetch,
): Promise<Loaded[]> {
  const signal = AbortSignal.timeout(20_000)
  async function read(path: string) {
    const response = await fetcher(evidencePath + packPath + path, { signal })
    requireThat(response.ok, `Could not load ${path} (HTTP ${response.status})`)
    return new Uint8Array(await response.arrayBuffer())
  }
  const utf8 = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
  const index: unknown = JSON.parse(utf8.decode(await read('index.json')))
  requireThat(object(index) && index.format === 'longnight-site-pack/1' && Array.isArray(index.cases),
    'Invalid guest log index')
  const all = index.cases.map((value: unknown) => {
    requireThat(object(value) && (value.case === 'table' || value.case === 'wrap' || value.case === 'none') &&
      value.body === `${value.case}.body.jsonl` && Array.isArray(value.runs), 'Invalid guest log index entry')
    // A short pack must not pass as a complete one: the count comes from the pre-registration, not from the pack.
    requireThat(value.runs.length === prereg.runsPerCase, `Expected ${prereg.runsPerCase} runs for the ${value.case} case`)
    const runs = value.runs.map((run: unknown) => {
      requireThat(object(run) && typeof run.log === 'string' && typeof run.header === 'string' &&
        !/[\r\n]/.test(run.header) && typeof run.log_sha256 === 'string' && sha.test(run.log_sha256),
      'Invalid guest log index entry')
      const parts = packLog.exec(run.log)
      requireThat(parts && parts[1] === value.case, 'Invalid guest log path')
      return { repo: run.log, file: parts[2], header: run.header, receipt: run.log_sha256 }
    })
    requireThat(new Set(runs.map((run) => run.repo)).size === runs.length, 'A guest log is listed twice')
    return { case: value.case as RunCase, body: value.body as string, runs }
  })
  // The whole index must be complete, even for a page that replays only two of the three cases.
  requireThat(all.length === guestCases.length &&
    guestCases.every((kind) => all.filter((entry) => entry.case === kind).length === 1), 'The guest pack is missing a case')
  const listed = all.filter((entry) => cases.includes(entry.case))
  requireThat(listed.length > 0, 'No guest logs asked for')

  const downloads = await Promise.allSettled(listed.map((entry) => read(entry.body)))
  onTransfer(downloads.every((result) => result.status === 'fulfilled'))
  const encoder = new TextEncoder()
  const loaded: Loaded[] = []
  for (const [at, group] of listed.entries()) {
    const download = downloads[at]
    let shared: { bytes: Uint8Array; text: string; body: RunBody } | { error: string }
    try {
      if (download.status === 'rejected') throw download.reason
      const text = utf8.decode(download.value)
      shared = { bytes: download.value, text, body: await readBody(splitLines(text), true) }
    } catch (error) {
      shared = { error: errorMessage(error) }
    }
    for (const [number, run] of group.runs.entries()) {
      const entry: Entry = { file: run.file, source: 'qnx-guest', replay: number === 0, repo: run.repo,
        place: { run: number + 1, of: group.runs.length } }
      try {
        if ('error' in shared) throw new Error(shared.error)
        const head = readHeader(run.header)
        requireThat(head.case === group.case && /^QNX(?:\s|$)/.test(head.guest), 'Log identity does not match the QNX guest pack')
        const headerBytes = encoder.encode(run.header)
        const whole = new Uint8Array(headerBytes.length + 1 + shared.bytes.length)
        whole.set(headerBytes)
        whole[headerBytes.length] = 0x0a
        whole.set(shared.bytes, headerBytes.length + 1)
        requireThat(await sha256(whole) === run.receipt, 'Rebuilt log SHA-256 differs from its receipt')
        const body = shared.text
        loaded.push({ entry, run: { ...head, ...shared.body }, text: () => `${run.header}\n${body}` })
      } catch (error) {
        loaded.push({ entry, error: errorMessage(error) })
      }
    }
  }
  const ids = new Map<string, number>()
  for (const { run } of loaded) if (run) ids.set(run.id, (ids.get(run.id) ?? 0) + 1)
  return loaded.map((row) => row.run && (ids.get(row.run.id) ?? 0) > 1 ?
    { entry: row.entry, error: 'Duplicate run ID' } : row)
}

/** A page says which of the two sources it is showing. The guest log is the default. */
export function otherSource(source: Source): Source {
  return source === 'qnx-guest' ? 'reference-model' : 'qnx-guest'
}
