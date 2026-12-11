import './styles/panel.css'
import { formatDay, loadEvidence, sourceLabel } from './evidence'
import { bridgeAddress, defaultBridge, faultHashRow, guestDateView, PanelLink, type Fault, type Hello, type LinkState,
  type PanelEvent, type Twin, type TwinName } from './panel-protocol'
import { byId } from './shared'

const stateChip = byId('stream-state')
const streamNote = byId('stream-note')
const address = byId<HTMLInputElement>('bridge-address')
const setup = byId<HTMLDetailsElement>('panel-setup')
const replayButton = byId<HTMLButtonElement>('panel-replay')
const reconnectButton = byId<HTMLButtonElement>('panel-reconnect')
const replayFile = byId('replay-file')
const faultCard = byId('panel-fault')
const footer = byId('panel-footer')
const watchdog = byId('panel-watchdog')
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)')
const windowSamples = 48
let selectedBridge = bridgeAddress(defaultBridge)
let linkState: LinkState = 'CONNECTING'
let lastGuestDate: string | undefined

class Trace {
  private points: { seq: number; value: number }[] = []
  private dirty = false
  private alive: Twin | undefined
  private state: Twin['state'] | 'NO DATA' | 'TRACE' = 'NO DATA'
  private line: Element
  private empty: HTMLElement
  private chip: HTMLElement

  constructor(private twin: TwinName) {
    this.line = byId(`${twin}-line`)
    this.empty = byId(`${twin}-empty`)
    this.chip = byId(`${twin}-state`)
  }

  reset() {
    this.alive = undefined
    this.clear()
    this.status('NO DATA')
    this.metadata()
  }

  status(state: Trace['state']) {
    this.state = state
    this.chip.textContent = state
    this.chip.dataset.state = state
    this.empty.textContent = state === 'STOPPED' ? 'Breaths stopped' : 'Waiting for breaths'
  }

  update(twin: Twin) {
    if (twin.state === 'ALIVE') {
      if (this.alive && (this.alive.restarts !== twin.restarts ||
        (this.alive.pid !== null && twin.pid !== null && this.alive.pid !== twin.pid))) this.clear()
      this.alive = twin.pid === null && this.alive ? { ...twin, pid: this.alive.pid } : twin
    }
    this.status(twin.state)
    this.metadata(twin)
  }

  private metadata(twin?: Twin) {
    byId(`${this.twin}-pid`).textContent = twin?.pid == null ? 'Unavailable' : String(twin.pid)
    byId(`${this.twin}-restarts`).textContent = twin ? String(twin.restarts) : 'Unavailable'
    byId(`${this.twin}-exe`).textContent = twin?.exe_sha256 ?? ''
    byId(`${this.twin}-exe-row`).hidden = !twin?.exe_sha256
  }

  private clear() {
    this.points = []
    this.line.removeAttribute('d')
    this.empty.hidden = false
    this.dirty = false
  }

  sample(seq: number, value: number) {
    if (this.state === 'STOPPED' || this.state === 'RESTARTING' || seq <= (this.points.at(-1)?.seq ?? -1)) return
    this.points.push({ seq, value })
    if (this.points.length > windowSamples) this.points.shift()
    this.dirty = true
  }

  draw() {
    if (!this.dirty) return
    this.dirty = false
    const path = this.points.map(({ seq, value }, index) => {
      const x = 12 + (windowSamples - this.points.length + index) * 12
      const y = (160 - 140 * value).toFixed(1)
      if (index > 0 && seq === this.points[index - 1].seq + 1) return `L${x} ${y}`
      return `M${x} ${y}h0`
    }).join(' ')
    this.line.setAttribute('d', path)
    this.empty.hidden = Boolean(path)
  }
}

const traces = { rt: new Trace('rt'), aged: new Trace('aged') }
let hello: Hello | undefined
let cancel: () => void = () => {}
let drawTimer: number | undefined

function drawSoon() {
  if (drawTimer !== undefined) return
  drawTimer = window.setTimeout(() => {
    drawTimer = undefined
    traces.rt.draw()
    traces.aged.draw()
  }, reducedMotion.matches ? 400 : 100)
}

/** Builds the guest date block only while guestDateView allows it, and removes it otherwise. */
function drawGuestDate() {
  const view = guestDateView(linkState, location.hostname, lastGuestDate)
  let block = document.getElementById('guest-date-block')
  if (!view.show) {
    block?.remove()
    return
  }
  if (!block) {
    block = document.createElement('div')
    block.id = 'guest-date-block'
    const heading = document.createElement('h2')
    heading.textContent = 'Guest date'
    const value = document.createElement('p')
    value.id = 'guest-date'
    value.className = 'mono'
    block.append(heading, value)
    footer.prepend(block)
  }
  const value = byId('guest-date')
  if (value.textContent !== view.text) value.textContent = view.text
}

function showLink(state: LinkState, note: string, finished = false) {
  linkState = state
  drawGuestDate()
  if (stateChip.textContent !== state) stateChip.textContent = state
  stateChip.dataset.state = state
  if (streamNote.textContent !== note) streamNote.textContent = note
  document.body.toggleAttribute('data-stale', finished && Boolean(hello) && state !== 'REPLAY')
  replayButton.hidden = !finished || state === 'REPLAY'
  reconnectButton.hidden = !finished
}

function reset() {
  cancel()
  hello = undefined
  replayButton.textContent = 'Replay the reference model'
  replayFile.hidden = true
  faultCard.hidden = true
  byId('fault-announcement').textContent = ''
  lastGuestDate = undefined
  drawGuestDate()
  watchdog.textContent = 'Watchdog unavailable'
  delete watchdog.dataset.state
  traces.rt.reset()
  traces.aged.reset()
}

function showFault(fault: Fault) {
  const heading = fault.defect === 'table' ? 'Alarm table full' : 'Counter wrap'
  const title = `${heading} in ventd-${fault.twin}`
  const day = fault.virtual_day.toFixed(6)
  byId('fault-title').textContent = title
  byId('fault-day').textContent = day
  const hash = faultHashRow(fault)
  byId('fault-hash-label').textContent = hash.label
  byId('fault-hash').textContent = hash.value
  byId('fault-forecast-row').hidden = !fault.forecast_interval
  byId('fault-forecast').textContent = fault.forecast_interval?.join(' to ') ?? ''
  const announcement = `Planted defect. ${title}. Virtual day ${day}.`
  const status = byId('fault-announcement')
  if (status.textContent !== announcement) status.textContent = announcement
  faultCard.hidden = false
}

function applyEvent(event: PanelEvent) {
  switch (event.type) {
    case 'hello':
      hello = event
      if (event.mode === 'REPLAY') {
        const source = event.source_kind === 'reference-model' ? sourceLabel('reference-model') : 'QNX GUEST LOG'
        showLink('REPLAY', `${source}. Illustrative breath traces and process states.`)
        replayFile.textContent = `REPLAY / ${source} / ${event.source_file}`
        replayFile.hidden = false
      } else {
        showLink('LIVE', 'Guest connected.')
      }
      break
    case 'breath':
      traces[event.twin].sample(event.seq, event.value)
      drawSoon()
      break
    case 'twin':
      traces[event.twin].update(event)
      break
    case 'fault':
      showFault(event)
      break
    case 'date':
      lastGuestDate = event.mode === 'REPLAY' ? undefined : event.guest_date
      drawGuestDate()
      break
    case 'watchdog':
      watchdog.dataset.state = event.state
      watchdog.textContent = `Watchdog ${event.state}`
      break
  }
}

function connect(url: URL) {
  reset()
  showLink('CONNECTING', 'Waiting for the guest.')
  const controller = new AbortController()
  const { signal } = controller
  const link = new PanelLink(performance.now())
  let deadline: number | undefined
  cancel = () => {
    controller.abort()
    window.clearTimeout(deadline)
  }

  function showEnd() {
    if (!link.ended) return false
    const note = link.state === 'STREAM ERROR' ? 'The bridge sent invalid data. Reconnect to try again.' :
      hello ? 'The bridge went quiet. Showing the last data received.' : 'No guest or mock answered.'
    showLink(link.state, note, true)
    controller.abort()
    window.clearTimeout(deadline)
    return true
  }

  function checkDeadline() {
    const now = performance.now()
    link.expire(now)
    if (!showEnd()) deadline = window.setTimeout(checkDeadline, link.expiresAt - now)
  }

  async function read() {
    try {
      const response = await fetch(new URL('/events', url), {
        method: 'GET', headers: { Accept: 'text/event-stream' }, credentials: 'omit',
        cache: 'no-store', referrerPolicy: 'no-referrer', redirect: 'error', signal,
      })
      if (signal.aborted || !response.ok) return
      const mediaType = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()
      if (!response.body || mediaType !== 'text/event-stream') {
        link.fail()
        showEnd()
        return
      }
      const reader = response.body.getReader()
      try {
        while (!signal.aborted) {
          const { value, done } = await reader.read()
          if (done || signal.aborted) return
          link.receive(value, performance.now(), applyEvent)
          if (showEnd()) return
        }
      } finally {
        reader.releaseLock()
      }
    } catch {
      // A refused connection or a dropped body reaches STREAM LOST at the byte deadline.
    }
  }

  checkDeadline()
  void read()
}

async function replay() {
  reset()
  const controller = new AbortController()
  let timer: number | undefined
  cancel = () => {
    controller.abort()
    window.clearInterval(timer)
  }
  showLink('REPLAY', 'Loading the reference model.')
  try {
    const rows = await loadEvidence(undefined, (path, options) => fetch(path, {
      ...options, signal: AbortSignal.any([controller.signal, options.signal ?? controller.signal]),
    }))
    if (controller.signal.aborted) return
    const candidates = rows.filter(({ entry, run }) =>
      entry.source === 'reference-model' && entry.replay && run?.failure != null)
    const picked = candidates.find(({ run }) => run?.case === 'wrap') ?? candidates[0]
    const run = picked?.run
    if (!run || run.failure === null || run.case === 'none') throw new Error('No reference model fault found')

    const note = `${sourceLabel('reference-model')}. Illustrative breath traces.`
    showLink('REPLAY', note, true)
    replayFile.hidden = false
    replayFile.textContent = `REPLAY / REFERENCE MODEL / ${picked.entry.file}`
    replayButton.hidden = false
    replayButton.textContent = 'Replay again'
    traces.rt.status('TRACE')
    traces.aged.status('TRACE')

    const wave = [0.13, 0.14, 0.45, 0.83, 0.76, 0.55, 0.28, 0.15]
    const end = windowSamples
    let seq = 0
    function sample() {
      const value = wave[seq % wave.length]
      traces.rt.sample(seq, value)
      if (seq < end) traces.aged.sample(seq, value)
      seq++
    }
    const failure: Fault = { type: 'fault', mode: 'REPLAY', twin: 'aged', defect: run.case,
      virtual_day: Number(formatDay(run.failure, 6)), receipt_sha256: run.digest }
    function finish() {
      traces.aged.status('STOPPED')
      showFault(failure)
    }
    if (reducedMotion.matches) {
      while (seq <= end) sample()
      traces.rt.draw()
      traces.aged.draw()
      finish()
      return
    }
    timer = window.setInterval(() => {
      sample()
      drawSoon()
      if (seq === end) finish()
      if (seq === end + 16) window.clearInterval(timer)
    }, 100)
  } catch {
    if (controller.signal.aborted) return
    showLink('REPLAY', 'The reference model log could not be loaded.', true)
    replayButton.hidden = false
  }
}

byId('bridge-form').addEventListener('submit', (event) => {
  event.preventDefault()
  try {
    const url = bridgeAddress(address.value)
    address.value = url.origin
    selectedBridge = url
    address.removeAttribute('aria-invalid')
    byId('setup-error').textContent = ''
    setup.open = false
    setup.querySelector('summary')?.focus()
    connect(url)
  } catch {
    address.setAttribute('aria-invalid', 'true')
    byId('setup-error').textContent = 'Use an HTTP or HTTPS loopback or private IP address.'
    address.focus()
  }
})
replayButton.addEventListener('click', () => void replay())
reconnectButton.addEventListener('click', () => connect(selectedBridge))

connect(selectedBridge)
