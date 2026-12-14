import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { replaysFrom } from '../src/home/player'
import { receiptChecks } from '../src/home/receipt'
import { dayNs, formatDay, loadEvidence, loadGuestPack, passesWindow, readRun, replayLabel, sourceLabel, type Run } from '../src/evidence'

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

  it('does not replay or compare a model failure outside its window', async () => {
    const changed = python(`
import hashlib, json, sys
from pathlib import Path
from tools.verify_evidence import canonical_event, DAY_NS
header, *events, footer = map(json.loads, Path(sys.argv[1]).read_text().splitlines())
events[-1]["vns"] = footer["failure_vns"] = 250 * DAY_NS
footer["normalized_sha256"] = hashlib.sha256(b"\\n".join(map(canonical_event, events))).hexdigest()
for row in [header, *events, footer]:
    print(json.dumps(row))
`, resolve(logs, names[1]))
    const run = await readRun(changed)
    expect(passesWindow(run)).toBe(false)
    const entry = { file: names[1], repo: names[1], source: 'reference-model', replay: true } as const
    expect.soft(replaysFrom([{ entry, run }]).length).toBe(0)

    const slot = { textContent: '' }
    vi.stubGlobal('fetch', async (path: string) => new Response(path.endsWith(names[1]) ? changed :
      readFileSync(resolve(logs, path.slice('/evidence/'.length)), 'utf8')))
    vi.stubGlobal('location', { hash: '' })
    const element = () => ({ dataset: {}, setAttribute() {}, append() {}, addEventListener() {} })
    vi.stubGlobal('document', {
      getElementById: (id: string) => id === 'model-wrap' ? slot : element(),
      createElement: element,
    })
    try {
      await import('../src/evidence-page')
      await vi.waitFor(() => expect(slot.textContent).not.toBe(''), { timeout: 5000 })
      expect(slot.textContent).toContain('The model failed its day rule.')
    } finally {
      vi.unstubAllGlobals()
    }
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

describe('counted QNX guest pack', () => {
  const pack = resolve(logs, 'counted-3')
  const files = (changes: Record<string, (text: string) => string> = {}) =>
    vi.fn(async (path: string) => {
      const name = path.split('/').at(-1) ?? ''
      const text = readFileSync(resolve(pack, name), 'utf8')
      return new Response(Object.hasOwn(changes, name) ? changes[name](text) : text)
    })

  it.each([
    [{}, 'PASS'],
    [{ kind: '\u0085\u001c' }, 'event kind or detail'],
    [{ kind: '\ufeff' }, 'PASS'],
    [{ kind: 'uncovered', member: 0xffffffff }, 'uncovered wait'],
    [{ kind: 'uncovered' }, 'reserved kind'],
    [{ kind: 'void' }, 'reserved kind'],
    [{ member: 0xffffffff }, 'reserved kind'],
    [{ member: 1 }, 'member slots'],
    [{ tid: 1 }, 'thread indexes'],
    [{ detail: { nested: ['\ud800'] } }, 'lone surrogate'],
    [{ detail: { '\udfff': true } }, 'lone surrogate'],
  ] as const)('checks the same rehashed wrap events as Python for %j', async (change, expected) => {
    const fixture = JSON.parse(python(`
import contextlib, hashlib, io, json, sys, tempfile
from pathlib import Path
from tools.verify_evidence import canonical_event, verify_logs
pack = Path(sys.argv[1])
index = json.loads((pack / "index.json").read_text())
group = next(g for g in index["cases"] if g["case"] == "wrap")
*events, footer = map(json.loads, (pack / group["body"]).read_text().splitlines())
events[0].update(json.loads(sys.argv[2]))
footer["normalized_sha256"] = hashlib.sha256(b"\\n".join(map(canonical_event, events))).hexdigest()
body = "".join(json.dumps(row) + "\\n" for row in [*events, footer])
output = io.StringIO()
with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(output):
    paths = []
    for run in group["runs"]:
        data = (run["header"] + "\\n" + body).encode()
        run["log_sha256"] = hashlib.sha256(data).hexdigest()
        path = Path(folder) / Path(run["log"]).name
        path.write_bytes(data)
        paths.append(path)
    passed = verify_logs(paths, counted=True)
print(json.dumps(dict(index=index, body=body, passed=passed, output=output.getvalue())))
`, pack, JSON.stringify(change)))
    expect(fixture.output).toContain(expected)
    expect(fixture.passed).toBe(expected === 'PASS')
    const rows = await loadGuestPack(['wrap'], undefined, files({
      'index.json': () => JSON.stringify(fixture.index),
      'wrap.body.jsonl': () => fixture.body,
    }))
    expect(rows).toHaveLength(5)
    for (const row of rows) {
      if (fixture.passed) expect(row.run && passesWindow(row.run)).toBe(true)
      else expect(row.error).toContain(expected)
    }
  })

  it('rebuilds all 15 logs to the bytes on their receipts and recomputes each hash', async () => {
    const transferred = vi.fn()
    const rows = await loadGuestPack(undefined, transferred, files())
    expect(transferred).toHaveBeenCalledWith(true)
    expect(rows).toHaveLength(15)
    expect(rows.every((row) => row.run && passesWindow(row.run) && row.entry.source === 'qnx-guest')).toBe(true)
    expect(rows.filter((row) => row.entry.replay).map((row) => row.run?.case)).toEqual(['table', 'wrap', 'none'])
    for (const row of rows) {
      const committed = readFileSync(resolve(root, row.entry.repo), 'utf8')
      expect(row.text?.()).toBe(committed)
      expect(row.run?.guest).toMatch(/^QNX /)
    }
    expect(new Set(rows.map((row) => row.run?.id)).size).toBe(15)
  })

  it('matches the Python verifier on a rebuilt guest log of each case', async () => {
    const rows = await loadGuestPack(undefined, undefined, files())
    for (const row of rows.filter((candidate) => candidate.entry.replay)) {
      const [digest, verdict] = python(`
from pathlib import Path
from sys import argv
from tools.verify_evidence import read_run, passes_window
run = read_run(Path(argv[1]))
print(run.digest, passes_window(run))
`, resolve(root, row.entry.repo)).split(' ')
      expect(row.run?.digest).toBe(digest)
      expect(verdict).toBe('True')
    }
  })

  it('finds one alarm-table hash on all 5 guest runs and on the host model, and no shared wrap hash', async () => {
    const rows = await loadGuestPack(undefined, undefined, files())
    const digests = (kind: string) => new Set(rows.filter((row) => row.run?.case === kind).map((row) => row.run?.digest))
    const model = { table: await readRun(quiet), wrap: await readRun(wrap) }
    expect(digests('table')).toEqual(new Set([model.table.digest]))
    expect(digests('wrap').size).toBe(1)
    expect(digests('wrap').has(model.wrap.digest)).toBe(false)
    const guestWrap = rows.find((row) => row.run?.case === 'wrap')?.run
    expect(formatDay(guestWrap?.failure ?? 0n, 6)).toBe('248.551389')
    expect(formatDay(model.wrap.failure ?? 0n, 6)).toBe('248.551348')
    expect(formatDay(model.table.failure ?? 0n, 6)).toBe('170.666667')
  })

  it('fails a run whose header changed, and a whole case whose events changed', async () => {
    const header = await loadGuestPack(['wrap'], undefined, files({
      'index.json': (text) => text.replace('2026-12-11T05:37:19Z', '2026-12-11T05:37:20Z'),
    }))
    expect(header.map((row) => row.error ?? 'ok')).toEqual(
      ['ok', 'Rebuilt log SHA-256 differs from its receipt', 'ok', 'ok', 'ok'])
    const transferred = vi.fn()
    const body = await loadGuestPack(['wrap', 'table'], transferred, files({
      'wrap.body.jsonl': (text) => text.replace('"tick":0', '"tick":1'),
    }))
    expect(body.filter((row) => row.entry.repo.includes('/wrap/')).map((row) => row.error))
      .toEqual(Array(5).fill('normalized_sha256 mismatch'))
    expect(body.filter((row) => row.entry.repo.includes('/table/')).every((row) => row.run)).toBe(true)
  })

  it('fails a run whose receipt hash was edited, and refuses a path outside the counted folder', async () => {
    const rows = await loadGuestPack(['wrap'], undefined, files({
      'index.json': (text) => text.replace(/"log_sha256": "0af85e7c/, '"log_sha256": "1af85e7c'),
    }))
    expect(rows[0].error).toBe('Rebuilt log SHA-256 differs from its receipt')
    await expect(loadGuestPack(['wrap'], undefined, files({
      'index.json': (text) => text.replace('evidence/counted-3/wrap/wrap-1', 'evidence/counted-3/wrap/../wrap-1'),
    }))).rejects.toThrow('Invalid guest log path')
  })

  it('keeps a rejected receipt in the guest total on Home', async () => {
    const rows = await loadGuestPack(['table'], undefined, files({
      'index.json': (text) => {
        const index = JSON.parse(text)
        for (const group of index.cases) group.runs[4].log_sha256 = '0'.repeat(64)
        return JSON.stringify(index)
      },
    }))
    expect(rows[4].error).toContain('receipt')
    expect(receiptChecks(replaysFrom(rows)[0])).toContain('Same event hash on 4 of 5 guest runs')
    expect(receiptChecks(replaysFrom(rows)[0])).toContain('1 guest run missing or rejected')
  })

  it('reports a missing body as a transfer failure and keeps the other case', async () => {
    const fetcher = vi.fn(async (path: string) => {
      const name = path.split('/').at(-1) ?? ''
      return name === 'wrap.body.jsonl' ? new Response(null, { status: 404 }) :
        new Response(readFileSync(resolve(pack, name), 'utf8'))
    })
    const transferred = vi.fn()
    const rows = await loadGuestPack(['table', 'wrap'], transferred, fetcher)
    expect(transferred).toHaveBeenCalledWith(false)
    expect(rows.filter((row) => row.run).length).toBe(5)
    expect(rows.filter((row) => row.error?.includes('404')).length).toBe(5)
  })
})

describe('an incomplete guest pack', () => {
  const pack = resolve(logs, 'counted-3')
  const withIndex = (change: (index: { cases: { case: string; runs: unknown[] }[] }) => void) =>
    vi.fn(async (path: string) => {
      const name = path.split('/').at(-1) ?? ''
      const text = readFileSync(resolve(pack, name), 'utf8')
      if (name !== 'index.json') return new Response(text)
      const index = JSON.parse(text)
      change(index)
      return new Response(JSON.stringify(index))
    })

  it('is refused when a case is missing, so 10 of 10 can never read as a full pass', async () => {
    const fetcher = withIndex((index) => { index.cases = index.cases.filter((entry) => entry.case !== 'wrap') })
    await expect(loadGuestPack(undefined, undefined, fetcher)).rejects.toThrow('The guest pack is missing a case')
    await expect(loadGuestPack(['table', 'wrap'], undefined, fetcher)).rejects.toThrow('The guest pack is missing a case')
    // Home asks for two cases. It still refuses an index that lost the third.
    const noFixed = withIndex((index) => { index.cases = index.cases.filter((entry) => entry.case !== 'none') })
    await expect(loadGuestPack(['table', 'wrap'], undefined, noFixed)).rejects.toThrow('The guest pack is missing a case')
  })

  it('is refused when a case holds fewer than five runs, or lists one log twice', async () => {
    const short = withIndex((index) => { for (const entry of index.cases) entry.runs.pop() })
    await expect(loadGuestPack(undefined, undefined, short)).rejects.toThrow('Expected 5 runs for the table case')
    const twice = withIndex((index) => { index.cases[1].runs[4] = index.cases[1].runs[0] })
    await expect(loadGuestPack(undefined, undefined, twice)).rejects.toThrow('A guest log is listed twice')
  })
})
