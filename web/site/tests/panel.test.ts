import { describe, expect, it } from 'vitest'
import { bridgeAddress, faultHashRow, guestDateView, PanelLink, parseEvent, type Fault, type PanelEvent } from '../src/panel-protocol'

const encoder = new TextEncoder()
const hello = { v: 1, boot_id: 'boot', guest_uname: 'QNX test\n' }
const heartbeat = { v: 1 }
const fault = {
  v: 1, twin: 'aged', defect: 'wrap', virtual_day: 248.551389,
  receipt_sha256: 'a'.repeat(64), forecast_interval: [247.1, 249.2],
}
const twin = { v: 1, twin: 'aged', state: 'ALIVE', pid: 100, restarts: 1, exe_sha256: 'a'.repeat(12) }
const breath = { v: 1, twin: 'aged', seq: 10, virtual_ms: 86400, value: 0.42 }

function message(type: string, data: object) {
  return `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`
}

describe('panel v1 event parser', () => {
  it.each([
    ['hello', hello],
    ['breath', breath],
    ['breath', { v: 1, twin: 'rt', seq: 2, real_ms: 100, value: 0 }],
    ['twin', twin],
    ['twin', { ...twin, state: 'STOPPED', pid: null, exe_sha256: null }],
    ['fault', fault],
    ['fault', { ...fault, defect: 'table', receipt_sha256: null }],
    ['date', { v: 1, guest_date: 'Thu Dec 10 09:08:07 EST 2026\n' }],
    ['watchdog', { v: 1, state: 'DOWN' }],
    ['heartbeat', heartbeat],
  ])('reads %s with its protocol fields', (type, payload) => {
    const fields = { ...payload }
    Reflect.deleteProperty(fields, 'v')
    expect(parseEvent(type, JSON.stringify(payload))).toEqual({ type, ...fields })
  })

  it.each([
    ['unknown', { v: 1 }],
    ['hello', { ...hello, v: 2 }],
    ['hello', { ...hello, mode: 'REPLAY' }],
    ['breath', { ...breath, twin: 'rt' }],
    ['breath', { ...breath, seq: Number.MAX_SAFE_INTEGER + 1 }],
    ['breath', { ...breath, value: 1.01 }],
    ['twin', { ...twin, pid: 0 }],
    ['watchdog', { v: 1, state: 'UNKNOWN' }],
    ['fault', { ...fault, defect: 'none' }],
    ['fault', { ...fault, forecast_interval: [250, 249] }],
    ['heartbeat', { v: 1, unexpected: true }],
    // A replay never shows a real clock: no guest date beside a virtual day.
    ['date', { v: 1, mode: 'REPLAY', guest_date: 'Thu Dec 10 09:08:07 EST 2026\n' }],
  ])('rejects invalid %s fields', (type, payload) => {
    expect(() => parseEvent(type, JSON.stringify(payload))).toThrow()
  })

  it('rejects duplicate fields and nonfinite values', () => {
    expect(() => parseEvent('heartbeat', '{"v":1,"v":1}')).toThrow()
    const input = JSON.stringify(breath).replace('0.42', '1e3000')
    expect(() => parseEvent('breath', input)).toThrow()
  })
})

describe('panel link', () => {
  function connection() {
    const link = new PanelLink(0)
    const events: PanelEvent[] = []
    const receive = (text: string | Uint8Array, now: number) =>
      link.receive(typeof text === 'string' ? encoder.encode(text) : text, now, (event) => events.push(event))
    return { link, events, receive }
  }

  it.each([2, 99])('rejects sequence %i after 99 in the same process', (seq) => {
    const { link, events, receive } = connection()
    receive(message('hello', hello) + message('twin', twin) + message('breath', { ...breath, seq: 99 }), 1)
    receive(message('twin', { ...twin, pid: null }) + message('twin', twin) +
      message('breath', { ...breath, seq }) + message('heartbeat', heartbeat), 2)
    expect(link.state).toBe('STREAM ERROR')
    expect(events.filter((event) => event.type === 'breath')).toHaveLength(1)
    expect(events.at(-1)?.type).toBe('twin')
  })

  it('resets only the restarted process and permits gaps', () => {
    const { link, receive } = connection()
    const rt = { v: 1, twin: 'rt', seq: 2, real_ms: 100, value: 0 }
    receive(message('hello', hello) + message('twin', twin) + message('breath', breath) + message('breath', rt), 1)
    receive(message('twin', { ...twin, state: 'STOPPED' }) +
      message('twin', { ...twin, pid: 101, restarts: 2 }) + message('breath', { ...breath, seq: 0 }) +
      message('breath', breath), 2)
    expect(link.state).toBe('LIVE')
    receive(message('breath', rt), 3)
    expect(link.state).toBe('STREAM ERROR')
  })

  it('counts from startup through the first byte deadline', () => {
    const { link, receive } = connection()
    receive(new Uint8Array(), 1200)
    link.expire(1499)
    expect(link.state).toBe('CONNECTING')
    link.expire(1500)
    expect(link.state).toBe('STREAM LOST')
  })

  it('counts any body bytes even without a complete frame', () => {
    const { link, receive } = connection()
    receive(': this is a comment\n\n', 1400)
    receive('event: hel', 2800)
    link.expire(4299)
    expect(link.state).toBe('CONNECTING')
    link.expire(4300)
    expect(link.state).toBe('STREAM LOST')
  })

  it('accepts UTF-8 and CRLF split at arbitrary byte boundaries, plus multiple frames per read', () => {
    const { link, events, receive } = connection()
    const input = message('hello', { ...hello, guest_uname: 'QNX Caf\u00e9\n' }).replaceAll('\n', '\r\n')
    for (const byte of encoder.encode(input)) receive(Uint8Array.of(byte), 1)
    receive(message('heartbeat', heartbeat) + message('date', { v: 1, guest_date: 'verbatim\n' }), 2)
    expect(link.state).toBe('LIVE')
    expect(events).toEqual([
      { type: 'hello', boot_id: 'boot', guest_uname: 'QNX Caf\u00e9\n' },
      { type: 'heartbeat' },
      { type: 'date', guest_date: 'verbatim\n' },
    ])
  })

  it('keeps the replay source consistent for the entire stream', () => {
    const { link, events, receive } = connection()
    receive(message('hello', { ...hello, mode: 'REPLAY', source_kind: 'reference-model', source_file: 'wrap.jsonl' }), 1)
    receive(message('heartbeat', { ...heartbeat, mode: 'REPLAY' }), 2)
    expect(link.state).toBe('REPLAY')
    receive(message('heartbeat', heartbeat), 3)
    expect(link.state).toBe('STREAM ERROR')
    expect(events.map(({ type }) => type)).toEqual(['hello', 'heartbeat'])
  })

  it.each([
    'event: heartbeat\ndata: {\n\n',
    message('heartbeat', { v: 2 }),
    message('hello', hello),
    'bad framing\n\n',
    ':' + 'x'.repeat(16 * 1024),
    Uint8Array.of(0xff),
  ])('latches an invalid frame until a new connection', (bad) => {
    const { link, events, receive } = connection()
    receive(message('hello', hello), 1)
    receive(typeof bad === 'string' ? bad + message('heartbeat', heartbeat) : bad, 2)
    link.expire(2000)
    receive(message('hello', hello), 2001)
    expect(link.state).toBe('STREAM ERROR')
    expect(events).toHaveLength(1)
    const next = connection()
    next.receive(message('hello', hello), 1)
    expect(next.link.state).toBe('LIVE')
  })

  it('rejects a non-hello payload at startup', () => {
    const { link, receive } = connection()
    receive(message('heartbeat', heartbeat), 1)
    expect(link.state).toBe('STREAM ERROR')
  })
})

describe('bridge address', () => {
  it.each(['http://localhost:8091', 'http://127.0.0.1:8091', 'https://10.1.0.1', 'http://172.31.255.254',
    'http://192.168.1.222', 'http://[::1]:8080', 'http://[fd12::1]'])('accepts %s', (value) => {
    expect(bridgeAddress(value).origin).toBe(value)
  })
  it.each(['https://example.org', 'http://8.8.8.8', 'http://172.32.0.1', 'http://[2001:db8::1]',
    'http://127.0.0.1@example.org', 'http://localhost/events', 'http://127.0.0.1?next=bad',
    'http://127.1', 'http://0x7f000001', 'file:///127.0.0.1', 'http://localhost:99999'])('rejects %s', (value) => {
    expect(() => bridgeAddress(value)).toThrow()
  })
})

describe('fault hash row', () => {
  const base: Fault = { type: 'fault', twin: 'aged', defect: 'table', virtual_day: 170.666667, receipt_sha256: null }
  it('names a replayed hash as the normalized event hash', () => {
    expect(faultHashRow({ ...base, mode: 'REPLAY', receipt_sha256: 'b'.repeat(64) })).toEqual({ label: 'Event SHA-256', value: 'b'.repeat(64) })
  })
  it('says a live fault has no hash yet while the run log is still open, instead of showing Pending', () => {
    expect(faultHashRow(base)).toEqual({ label: 'Event SHA-256', value: 'Not sent yet. The bridge sends it once warpd closes the run log.' })
  })
  it('names a live hash as the run\'s event hash when it arrives', () => {
    expect(faultHashRow({ ...base, receipt_sha256: 'c'.repeat(64) })).toEqual({ label: 'Event SHA-256', value: 'c'.repeat(64) })
  })
})

describe('guest date', () => {
  // A real date beside a virtual day is never public: only a person running the bench
  // on their own machine sees it, and only while the stream is LIVE.
  it('is shown in LIVE mode on the local machine', () => {
    for (const host of ['localhost', '127.0.0.1', '[::1]']) {
      expect(guestDateView('LIVE', host, 'Fri Dec 11 2026')).toEqual({ show: true, text: 'Fri Dec 11 2026' })
    }
  })
  it('is not rendered in replay mode, even locally', () => {
    expect(guestDateView('REPLAY', 'localhost', 'Fri Dec 11 2026')).toEqual({ show: false })
  })
  it('is not rendered on the deployed site, even if a live stream reaches it', () => {
    expect(guestDateView('LIVE', 'long-night-web.vercel.app', 'Fri Dec 11 2026')).toEqual({ show: false })
    expect(guestDateView('LIVE', 'localhost.example.com', 'Fri Dec 11 2026')).toEqual({ show: false })
  })
  it('is not rendered before a date arrives or once the stream ends', () => {
    expect(guestDateView('LIVE', 'localhost', undefined)).toEqual({ show: false })
    for (const state of ['CONNECTING', 'STREAM LOST', 'STREAM ERROR'] as const) {
      expect(guestDateView(state, 'localhost', 'Fri Dec 11 2026')).toEqual({ show: false })
    }
  })
})
