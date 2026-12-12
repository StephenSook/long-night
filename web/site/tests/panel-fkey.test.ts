import { afterEach, describe, expect, it, vi } from 'vitest'
import { alreadyRequested, describeSwapAnswer, fkeyView, isFKeyPress, restartLine, sendSwap, swapRequest,
  tokenKey, tokenProblem } from '../src/panel-fkey'
import type { LinkState, Twin } from '../src/panel-protocol'

const token = '5f'.repeat(32)
const bridge = new URL('http://127.0.0.1:8091')
const local = bridge
const key = (over: Partial<Parameters<typeof isFKeyPress>[0]> = {}) =>
  ({ key: 'f', ctrlKey: false, metaKey: false, altKey: false, repeat: false, target: { tagName: 'BODY' }, ...over })

describe('where the F key exists', () => {
  it('is shown and pressable only on a live bench served from this machine', () => {
    expect(fkeyView('LIVE', '127.0.0.1', true, local)).toEqual({ show: true, enabled: true })
    expect(fkeyView('LIVE', 'localhost', true, local)).toEqual({ show: true, enabled: true })
  })

  it.each<LinkState>(['REPLAY', 'CONNECTING', 'STREAM LOST', 'STREAM ERROR'])(
    'is never shown in %s without a live hello (a replay or a recorded bench)', (state) => {
      expect(fkeyView(state, '127.0.0.1', false, local)).toEqual({ show: false, enabled: false })
    })

  it('is never shown on the public site, even live', () => {
    expect(fkeyView('LIVE', 'long-night-web.vercel.app', true, local)).toEqual({ show: false, enabled: false })
  })

  it('is never shown for a bridge off this machine, so the token never leaves it', () => {
    for (const address of ['http://192.168.1.20:8091', 'http://10.0.0.5:8091', 'http://[fd00::1]:8091']) {
      expect(fkeyView('LIVE', '127.0.0.1', true, new URL(address)), address).toEqual({ show: false, enabled: false })
    }
    expect(fkeyView('LIVE', '127.0.0.1', true, new URL('http://localhost:9000'))).toEqual({ show: true, enabled: true })
    expect(fkeyView('LIVE', '127.0.0.1', true, new URL('http://[::1]:8091'))).toEqual({ show: true, enabled: true })
  })

  it('stays on screen but cannot be pressed once a live stream is lost', () => {
    expect(fkeyView('STREAM LOST', '127.0.0.1', true, local)).toEqual({ show: true, enabled: false })
  })
})

describe('the F key press', () => {
  it('is a plain f or F', () => {
    expect(isFKeyPress(key())).toBe(true)
    expect(isFKeyPress(key({ key: 'F' }))).toBe(true)
  })

  it('ignores other keys, modifiers and key repeat', () => {
    for (const over of [{ key: 'g' }, { ctrlKey: true }, { metaKey: true }, { altKey: true }, { repeat: true }]) {
      expect(isFKeyPress(key(over)), JSON.stringify(over)).toBe(false)
    }
  })

  it('ignores an f typed into a field, such as the token (which holds f characters)', () => {
    for (const target of [{ tagName: 'INPUT' }, { tagName: 'textarea' }, { tagName: 'SELECT' },
      { tagName: 'DIV', isContentEditable: true }]) {
      expect(isFKeyPress(key({ target })), JSON.stringify(target)).toBe(false)
    }
  })

  it('does nothing in replay: the panel acts only when the key is a press and the control is enabled', () => {
    // The panel's handler is `isFKeyPress(event) && fkeyView(...).enabled`; in replay that is false.
    expect(isFKeyPress(key()) && fkeyView('REPLAY', '127.0.0.1', false, local).enabled).toBe(false)
  })
})

describe('the request', () => {
  it('sends the token only in its header, never in the URL', () => {
    const { url, init } = swapRequest(bridge, token)
    expect(url).toBe('http://127.0.0.1:8091/swap-fixed')
    expect(url).not.toContain(token)
    expect(init.method).toBe('POST')
    expect(init.body).toBeUndefined()
    expect(init.headers).toEqual({ 'X-Swap-Token': token })
    expect(init.credentials).toBe('omit')
    expect(init.referrerPolicy).toBe('no-referrer')
  })

  it('sends no header at all when no token was given, so the bridge refuses it', () => {
    expect(swapRequest(bridge, '').init.headers).toEqual({})
  })

  it('never takes a path or query from the bridge address', () => {
    expect(swapRequest(new URL('http://127.0.0.1:8091/events?x=1'), token).url).toBe('http://127.0.0.1:8091/swap-fixed')
  })

  it('checks a token before sending it', () => {
    expect(tokenProblem(token)).toBeUndefined()
    expect(tokenProblem('')).toBeUndefined()
    expect(tokenProblem('5F'.repeat(32))).toBe('A bench token holds only 0-9 and a-f.')
    expect(tokenProblem('abc def')).toBe('A bench token holds only 0-9 and a-f.')
  })

  it('keeps the token under one sessionStorage key', () => {
    expect(tokenKey).toBe('longnight.swapToken')
  })
})

describe('the answer in plain words', () => {
  const recorded = { v: 1, swap: 'fixed', warpctl_exit: 0,
    message: "warpctl: warpd recorded it at virtual day 6.300000: the aged copy's next start runs the fixed build" }

  it.each<[number | null, unknown, string, string]>([
    [200, recorded, 'requested', "Requested at virtual day 6.300000. The aged copy's next start runs the fixed build."],
    [403, { v: 1, error: 'a missing or wrong swap token' }, 'refused', 'Refused: no token, or a wrong one.'],
    [403, { v: 1, error: "only the host's forward may press F" }, 'refused', "Refused: only this Mac's forward may press F."],
    [403, { v: 1, error: 'this page may not press F' }, 'refused', 'Refused: this page may not press F.'],
    [403, { v: 1, error: 'constructor' }, 'refused', 'Refused by the bridge.'],
    [409, { v: 1, error: 'a swap request is already running' }, 'already', 'Already requested. The bridge is still asking warpd.'],
    [409, { v: 1, swap: 'fixed', warpctl_exit: 1, message: 'warpctl: warpd refused the swap to the fixed build: Operation not permitted' },
      'refused', 'Refused by warpd: warpd refused the swap to the fixed build: Operation not permitted.'],
    [503, { v: 1, swap: 'fixed', warpctl_exit: 86, message: 'warpctl: no warpd' }, 'no-run', 'No aged run is open. Nothing was requested.'],
    [503, null, 'error', 'The bridge is busy. Try again.'],
    [400, { v: 1, error: 'POST /swap-fixed takes no body' }, 'error', 'The bridge refused a malformed request.'],
    [500, { v: 1, error: 'could not start warpctl' }, 'error', 'The bridge could not run warpctl.'],
    [null, null, 'error', 'No answer from the bridge.'],
  ])('status %s', (status, body, kind, text) => {
    expect(describeSwapAnswer(status, body)).toEqual({ kind, text })
  })

  it('never calls a 200 without warpctl exit 0 a request', () => {
    expect(describeSwapAnswer(200, { v: 1 }).kind).toBe('error')
  })

  it('has a local answer for a second press after a request', () => {
    expect(alreadyRequested.kind).toBe('already')
  })
})

describe('sending', () => {
  afterEach(() => vi.restoreAllMocks())

  it('posts once and reads the bridge answer, logging nothing', async () => {
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((name) => vi.spyOn(console, name))
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ v: 1, error: 'a missing or wrong swap token' }),
      { status: 403, headers: { 'Content-Type': 'application/json' } }))
    const answer = await sendSwap(fetchImpl as unknown as typeof fetch, bridge, token)
    expect(answer).toEqual({ kind: 'refused', text: 'Refused: no token, or a wrong one.' })
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).not.toContain(token)
    expect(init.headers).toEqual({ 'X-Swap-Token': token })
    for (const spy of logs) expect(spy).not.toHaveBeenCalled()
  })

  it('says no answer came when the fetch itself fails (a refused preflight or no bridge)', async () => {
    const fetchImpl = vi.fn(async () => { throw new TypeError('Failed to fetch') })
    expect(await sendSwap(fetchImpl as unknown as typeof fetch, bridge, token)).toEqual(
      { kind: 'error', text: 'No answer from the bridge.' })
  })

  it('reads an answer with a body that is not JSON by its status', async () => {
    const fetchImpl = vi.fn(async () => new Response('', { status: 503 }))
    expect((await sendSwap(fetchImpl as unknown as typeof fetch, bridge, token)).text).toBe('The bridge is busy. Try again.')
  })
})

describe('after the restart', () => {
  const twin = (over: Partial<Twin>): Twin =>
    ({ type: 'twin', twin: 'aged', state: 'ALIVE', pid: 7, restarts: 0, exe_sha256: 'aaaaaaaaaaaa', ...over })
  const press = { restarts: 0, exe: 'aaaaaaaaaaaa' }

  it('names the fixed build once the aged copy is back with a new binary', () => {
    expect(restartLine(press, twin({ restarts: 1, exe_sha256: 'bbbbbbbbbbbb' })))
      .toBe('Restarted on the fixed build. SHA-256 prefix bbbbbbbbbbbb, was aaaaaaaaaaaa.')
  })

  it('says so when the restart kept the same binary', () => {
    expect(restartLine(press, twin({ restarts: 1 }))).toBe('Restarted on the same build, SHA-256 prefix aaaaaaaaaaaa.')
  })

  it('says nothing before a request, before the restart, or while the copy is down', () => {
    expect(restartLine(undefined, twin({ restarts: 1, exe_sha256: 'bbbbbbbbbbbb' }))).toBeUndefined()
    expect(restartLine(press, twin({}))).toBeUndefined()
    expect(restartLine(press, twin({ restarts: 1, state: 'STOPPED', exe_sha256: null }))).toBeUndefined()
  })

  it('does not call it the fixed build when the binary before F was unknown', () => {
    expect(restartLine({ restarts: 0, exe: null }, twin({ restarts: 1, exe_sha256: 'bbbbbbbbbbbb' })))
      .toBe('Restarted. Binary SHA-256 prefix bbbbbbbbbbbb.')
  })
})
