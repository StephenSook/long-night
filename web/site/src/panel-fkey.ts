import { onBenchMachine, type LinkState, type Twin } from './panel-protocol'

/**
 * The F key (docs/PANEL-PROTOCOL.md, POST /swap-fixed): ask warpd for the fixed build at
 * the aged copy's next start. It exists only for a live bench on this machine. A replay,
 * a recorded bench and the public site never show it and never send it.
 */
export function fkeyView(state: LinkState, hostname: string, liveHello: boolean, bridge: URL):
  { show: boolean; enabled: boolean } {
  // The bench's bridge is always the guest's forward on this Mac. A bridge elsewhere (Setup
  // takes private network addresses for reading) never gets the token.
  const show = liveHello && onBenchMachine(hostname) && onBenchMachine(bridge.hostname)
  return { show, enabled: show && state === 'LIVE' }
}

type KeyLike = {
  key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; repeat: boolean
  target: unknown
}

/** A plain F (either case), not held down, and not typed into a field such as the token. */
export function isFKeyPress(event: KeyLike): boolean {
  if (event.key.toLowerCase() !== 'f' || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return false
  const target = event.target as { tagName?: unknown; isContentEditable?: unknown } | null
  const tag = typeof target?.tagName === 'string' ? target.tagName.toUpperCase() : ''
  return !['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) && target?.isContentEditable !== true
}

/** sessionStorage only: never a URL, never localStorage, never a log. */
export const tokenKey = 'longnight.swapToken'

/** A token the panel will send, or why not. Empty is sent without the header: the bridge refuses it. */
export function tokenProblem(token: string): string | undefined {
  return /^[0-9a-f]*$/.test(token) ? undefined : 'A bench token holds only 0-9 and a-f.'
}

/** The request: the token goes only in its header. The URL carries no query and no token. */
export function swapRequest(bridge: URL, token: string): { url: string; init: RequestInit } {
  const headers: Record<string, string> = token ? { 'X-Swap-Token': token } : {}
  return {
    url: new URL('/swap-fixed', bridge.origin).href,
    init: { method: 'POST', headers, credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer', redirect: 'error' },
  }
}

export type SwapAnswer = {
  kind: 'requested' | 'refused' | 'already' | 'no-run' | 'error'
  text: string
}

const refusals: Record<string, string> = {
  'a missing or wrong swap token': 'Refused: no token, or a wrong one.',
  "only the host's forward may press F": "Refused: only this Mac's forward may press F.",
  'this page may not press F': 'Refused: this page may not press F.',
}

export const alreadyRequested: SwapAnswer = {
  kind: 'already', text: "Already requested. The aged copy's next start runs the fixed build.",
}

function field(body: unknown, name: string): unknown {
  return body !== null && typeof body === 'object' ? (body as Record<string, unknown>)[name] : undefined
}

/** The bridge's answer in plain words. status is null when no answer came at all. */
export function describeSwapAnswer(status: number | null, body: unknown): SwapAnswer {
  const error = field(body, 'error')
  const message = field(body, 'message')
  const exit = field(body, 'warpctl_exit')
  if (status === null) return { kind: 'error', text: 'No answer from the bridge.' }
  if (status === 200 && exit === 0) {
    const day = typeof message === 'string' ? /recorded it at virtual day (\d+(?:\.\d+)?)/.exec(message)?.[1] : undefined
    return {
      kind: 'requested',
      text: `Requested${day ? ` at virtual day ${day}` : ''}. The aged copy's next start runs the fixed build.`,
    }
  }
  if (status === 403) {
    const known = typeof error === 'string' && Object.hasOwn(refusals, error)
    return { kind: 'refused', text: known ? refusals[error] : 'Refused by the bridge.' }
  }
  if (status === 409 && error === 'a swap request is already running') {
    return { kind: 'already', text: 'Already requested. The bridge is still asking warpd.' }
  }
  if (status === 409 && exit === 1) {
    const reason = typeof message === 'string' ? message.replace(/^warpctl: /, '').replace(/\.$/, '').trim() : ''
    return { kind: 'refused', text: reason ? `Refused by warpd: ${reason}.` : 'Refused by warpd.' }
  }
  if (status === 503 && exit === 86) return { kind: 'no-run', text: 'No aged run is open. Nothing was requested.' }
  if (status === 503) return { kind: 'error', text: 'The bridge is busy. Try again.' }
  if (status === 400) return { kind: 'error', text: 'The bridge refused a malformed request.' }
  if (status === 500) return { kind: 'error', text: 'The bridge could not run warpctl.' }
  return { kind: 'error', text: `Unexpected answer from the bridge (${status}).` }
}

/** Sends F and reads the answer. It logs nothing. */
export async function sendSwap(fetchImpl: typeof fetch, bridge: URL, token: string): Promise<SwapAnswer> {
  const { url, init } = swapRequest(bridge, token)
  let response: Response
  try {
    response = await fetchImpl(url, init)
  } catch {
    // A refused connection, or a preflight the bridge did not allow.
    return describeSwapAnswer(null, null)
  }
  // An answer whose body is not JSON is read by its status alone.
  const body: unknown = await response.json().catch(() => null)
  return describeSwapAnswer(response.status, body)
}

/** The aged copy at the moment the bridge said "requested". */
export type Press = { restarts: number; exe: string | null }

/**
 * After a requested F: once the aged copy is ALIVE again with a higher restart count,
 * its binary hash says which build it runs. It is called the fixed build only when the
 * hash differs from the one it had when F was requested.
 */
export function restartLine(press: Press | undefined, aged: Twin | undefined): string | undefined {
  if (!press || !aged || aged.state !== 'ALIVE' || aged.restarts <= press.restarts || !aged.exe_sha256) return undefined
  if (!press.exe) return `Restarted. Binary SHA-256 prefix ${aged.exe_sha256}.`
  if (aged.exe_sha256 === press.exe) return `Restarted on the same build, SHA-256 prefix ${aged.exe_sha256}.`
  return `Restarted on the fixed build. SHA-256 prefix ${aged.exe_sha256}, was ${press.exe}.`
}
