import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { dayNs, loadEvidence, passesWindow, readRun, replayLabel, sourceLabel, type Run } from '../src/evidence'

const root = resolve(import.meta.dirname, '../../..')
const logs = resolve(root, 'web/site/public/evidence')
const names = ['model-ward-quiet.jsonl', 'model-wrap.jsonl']
const wrap = readFileSync(resolve(logs, names[1]), 'utf8')
const quiet = readFileSync(resolve(logs, names[0]), 'utf8')

function python(script: string, ...args: string[]) {
  return execFileSync('python3', ['-c', script, ...args], { cwd: root, encoding: 'utf8' }).trim()
}

async function validRun() {
  return readRun(wrap)
}

describe('Python evidence parity', () => {
  it.each(names)('matches the Python verifier for %s', async (name) => {
    const path = resolve(logs, name)
    const [digest, verdict] = python(`
from pathlib import Path
from sys import argv
from tools.verify_evidence import read_run, passes_window
run = read_run(Path(argv[1]))
print(run.digest, passes_window(run))
`, path).split(' ')
    const run = await readRun(readFileSync(path, 'utf8'))
    expect(run.digest).toBe(digest)
    expect(passesWindow(run)).toBe(verdict === 'True')
  })

  it('matches Python for large integers, nested Unicode and float tokens', async () => {
    const log = python(`
import hashlib
import json
from pathlib import Path
from sys import argv
from tools.verify_evidence import canonical_event
lines = Path(argv[1]).read_text().splitlines()
header, event, *_, footer = map(json.loads, lines)
header["seed"] = 2**64 - 1
event["vns"] = 2**64 - 1
event["kind"] = "test"
event["detail"] = {"\\ue000": 3, "\\U0001f315": ["\\u007f", "\\u2028", -0.0, 1e-7, 1e20, 1.0, 0.0001],
                   "10": 2**64+1, "2": True, "__proto__": {"constructor": None}}
footer.update(outcome="NO_FAILURE", failure_vns=None, events=1,
              normalized_sha256=hashlib.sha256(canonical_event(event)).hexdigest())
for record in (header, event, footer):
    print(json.dumps(record))
`, resolve(logs, names[1]))
    const run = await readRun(log)
    expect(run.last).toBe(2n ** 64n - 1n)
    expect(run.events[0].detail['10']).toBe(2n ** 64n + 1n)
    expect(run.digest).toBe(JSON.parse(log.split('\n').at(-1) ?? '').normalized_sha256)
  })

  it('rejects changed events, duplicate keys, malformed input and a forged result', async () => {
    await expect(readRun(wrap.replace('"tick":0', '"tick":1'))).rejects.toThrow('normalized_sha256')
    await expect(readRun(wrap.replace('"tick":0', '"tick":0,"tick":0'))).rejects.toThrow('Duplicate JSON key')
    await expect(readRun(wrap.replace('"tick":0', '"tick":01'))).rejects.toThrow()
    await expect(readRun(wrap + '\n')).rejects.toThrow()
    await expect(readRun(wrap.replace(/"failure_vns":\d+/, '"failure_vns":0'))).rejects.toThrow('first fail event')
    await expect(readRun(wrap.replace(/"started_utc":"[^"]+"/, '"started_utc":"2026-02-30T00:00:00Z"'))).rejects.toThrow('UTC')
  })
})

describe('PREREG rules', () => {
  it.each([
    ['table', 170_666n, 170_667n], ['wrap', 248_551n, 248_552n],
  ] as const)('checks both inclusive %s bounds', async (kind, lower, upper) => {
    const base = { ...await validRun(), case: kind }
    const low = lower * dayNs / 1000n
    const high = upper * dayNs / 1000n
    expect(passesWindow({ ...base, failure: low })).toBe(true)
    expect(passesWindow({ ...base, failure: high })).toBe(true)
    expect(passesWindow({ ...base, failure: low - 1n })).toBe(false)
    expect(passesWindow({ ...base, failure: high + 1n })).toBe(false)
    expect(passesWindow({ ...base, failure: null, outcome: 'NO_FAILURE' })).toBe(false)
    expect(passesWindow({ ...base, outcome: 'VOID' })).toBe(false)
  })

  it('checks the fixed-run horizon for both outcomes', async () => {
    const horizon = 3652n * dayNs
    const fixed: Run = { ...await validRun(), case: 'none', outcome: 'NO_FAILURE', failure: null, last: horizon }
    expect(passesWindow(fixed)).toBe(true)
    expect(passesWindow({ ...fixed, last: horizon - 1n })).toBe(false)
    expect(passesWindow({ ...fixed, failure: horizon, outcome: 'FAIL_DETECTED' })).toBe(true)
    expect(passesWindow({ ...fixed, failure: horizon - 1n, outcome: 'FAIL_DETECTED' })).toBe(false)
  })
})

type MockEntry = { file: string; source: string; replay: boolean }
const model = { file: 'model-wrap.jsonl', source: 'reference-model', replay: true }
function fetchLogs(entries: MockEntry[], files: Record<string, string>) {
  return vi.fn(async (path: string) => {
    const name = path.split('/').at(-1) ?? ''
    if (name === 'manifest.json') return Response.json(entries)
    return Object.hasOwn(files, name) ? new Response(files[name]) : new Response(null, { status: 404 })
  })
}

describe('file-driven loader', () => {
  it('loads a mix of models and a guest replacement through the manifest', async () => {
    const guest = { file: 'guest-wrap.jsonl', source: 'qnx-guest', replay: true }
    const guestLog = wrap.replace('"guest_uname":"reference-model"', '"guest_uname":"QNX test fixture"')
      .replace(/"run_id":"[^"]+"/, '"run_id":"guest-fixture-unit-test"')
    const files = { 'guest-wrap.jsonl': guestLog, 'model-ward-quiet.jsonl': quiet }
    const fetcher = fetchLogs([{ ...model, file: 'model-ward-quiet.jsonl' }, guest], files)
    const transferred = vi.fn()
    const rows = await loadEvidence(transferred, fetcher)
    expect(rows.map((row) => [row.entry.source, row.run?.case])).toEqual([
      ['reference-model', 'table'], ['qnx-guest', 'wrap'],
    ])
    expect(transferred).toHaveBeenCalledWith(true)
    expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
      '/evidence/manifest.json', '/evidence/model-ward-quiet.jsonl', '/evidence/guest-wrap.jsonl',
    ])
  })

  it('keeps the good run if another file is missing and reports transfer failure', async () => {
    const fetcher = fetchLogs([model, { ...model, file: 'missing.jsonl' }], { [model.file]: wrap })
    const transferred = vi.fn()
    const rows = await loadEvidence(transferred, fetcher)
    expect(rows[0].run?.case).toBe('wrap')
    expect(rows[1].error).toContain('404')
    expect(transferred).toHaveBeenCalledWith(false)
  })

  it('rejects path traversal, false source labels and duplicate run IDs', async () => {
    await expect(loadEvidence(undefined, fetchLogs([{ ...model, file: '../bad.jsonl' }], {})))
      .rejects.toThrow('Invalid evidence manifest')
    const forged = await loadEvidence(undefined, fetchLogs([{ ...model, source: 'qnx-guest' }], { [model.file]: wrap }))
    expect(forged[0].error).toContain('identity')
    const repeated = await loadEvidence(undefined, fetchLogs([model, { ...model, file: 'copy.jsonl' }], {
      [model.file]: wrap, 'copy.jsonl': wrap,
    }))
    expect(repeated.map((row) => row.error)).toEqual(['Duplicate run ID', 'Duplicate run ID'])
  })
})

it('labels every replayed run REPLAY and keeps where it came from', () => {
  expect(replayLabel('reference-model')).toBe('REPLAY · REFERENCE MODEL, not a QNX run')
  expect(replayLabel('qnx-guest')).toBe('REPLAY · QNX GUEST LOG')
  for (const source of ['reference-model', 'qnx-guest'] as const) {
    expect(replayLabel(source)).toMatch(/^REPLAY\b/)
    expect(replayLabel(source)).toContain(sourceLabel(source))
  }
})
