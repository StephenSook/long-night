import './styles/panel.css'
import { agedRun, benchSteps, benchStory, horizonRun, loadBenches, panelPressed, showsRestart, virtualDay, type AgedRun, type Bench,
  type BenchStep } from './bench'
import { alreadyRequested, fkeyView, isFKeyPress, restartLine, sendSwap, tokenKey, tokenProblem, type Press,
  type SwapAnswer } from './panel-fkey'
import { bridgeAddress, defaultBridge, faultHashRow, guestDateView, PanelLink, startMode, type Fault, type Hello,
  type LinkState, type PanelEvent, type Twin, type TwinName } from './panel-protocol'
import { byId, node } from './shared'

const stateChip = byId('stream-state')
const streamNote = byId('stream-note')
const address = byId<HTMLInputElement>('bridge-address')
const setup = byId<HTMLDetailsElement>('panel-setup')
const replayButton = byId<HTMLButtonElement>('panel-replay')
const reconnectButton = byId<HTMLButtonElement>('panel-reconnect')
const replayFile = byId('replay-file')
const faultCard = byId('panel-fault')
const faultWait = byId('fault-wait')
const footer = byId('panel-footer')
const watchdog = byId('panel-watchdog')
const stepList = byId('panel-steps')
const stepCaption = byId('step-caption')
const picker = byId('bench-picker')
const ledger = byId('panel-ledger')
const repo = byId('main').dataset.repo ?? ''
const ledeReplay = byId('lede-replay')
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)')
const windowSamples = 48
/** The pace of a replay is set here, by the page. It says nothing about the bench. */
const stepPause = 2600
let selectedBridge = bridgeAddress(defaultBridge)
let linkState: LinkState = 'CONNECTING'
let lastGuestDate: string | undefined
let recorded = false
/** The recorded bench being replayed, for the facts its run records add. */
let replayBench: Bench | undefined
/** The F key's state, for the current connection only. */
let liveHello = false
let agedNow: Twin | undefined
let press: Press | undefined
let pressing = false
let connection = 0

class Trace {
  private points: { seq: number; value: number }[] = []
  private dirty = false
  private alive: Twin | undefined
  private state: Twin['state'] | 'NO DATA' | 'ENDED' = 'NO DATA'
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

  get running() { return this.state === 'ALIVE' }

  /** A run that reached its horizon. The bridge marks it STOPPED; its own record says it ended well. */
  finish(text: string) {
    this.status('ENDED')
    this.clear()
    this.empty.textContent = text
  }

  status(state: Trace['state']) {
    this.state = state
    this.chip.textContent = state
    this.chip.dataset.state = state
    this.empty.textContent = state === 'STOPPED' ? 'Breaths stopped' : 'Waiting for breaths'
    byId(`${this.twin}-twin`).dataset.state = state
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
    // A recorded bench names its files under the twins, in drawLedger(). The card names them on a live bench.
    byId(`${this.twin}-exe-row`).hidden = recorded || !twin?.exe_sha256
  }

  private clear() {
    this.points = []
    this.line.removeAttribute('d')
    this.empty.hidden = false
    this.dirty = false
  }

  sample(seq: number, value: number) {
    if (this.state === 'STOPPED' || this.state === 'RESTARTING' || this.state === 'ENDED' ||
      seq <= (this.points.at(-1)?.seq ?? -1)) return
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

function savedToken(): string {
  try {
    return sessionStorage.getItem(tokenKey) ?? ''
  } catch {
    return ''
  }
}

function saveToken(value: string) {
  try {
    if (value) sessionStorage.setItem(tokenKey, value)
    else sessionStorage.removeItem(tokenKey)
  } catch {
    // No sessionStorage: the field still holds the token for this page.
  }
}

/** The F control: built only while fkeyView allows it, and removed otherwise (so a replay has none). */
function drawFKey() {
  const view = fkeyView(linkState, location.hostname, liveHello, selectedBridge)
  let block = document.getElementById('fkey-block')
  if (!view.show) {
    block?.remove()
    return
  }
  if (!block) {
    block = node('section', '', 'panel-fkey')
    block.id = 'fkey-block'
    block.setAttribute('aria-labelledby', 'fkey-title')
    const heading = node('h2', 'F key')
    heading.id = 'fkey-title'
    const form = node('form', '', 'fkey-form')
    form.id = 'fkey-form'
    const label = node('label', 'Bench token')
    label.htmlFor = 'fkey-token'
    const input = node('input', '')
    input.id = 'fkey-token'
    input.type = 'password'
    input.autocomplete = 'off'
    input.spellcheck = false
    input.placeholder = 'From .private/bench/swap-token'
    input.value = savedToken()
    input.addEventListener('input', () => saveToken(input.value.trim()))
    const button = node('button', 'Run the fixed build (F)', 'button button-lamp button-small')
    button.id = 'fkey-press'
    button.type = 'submit'
    button.setAttribute('aria-keyshortcuts', 'F')
    form.append(label, input, button)
    form.addEventListener('submit', (event) => {
      event.preventDefault()
      void pressF()
    })
    const answer = node('p', '', 'fkey-answer mono')
    answer.id = 'fkey-answer'
    answer.setAttribute('role', 'status')
    const restart = node('p', '', 'fkey-restart mono')
    restart.id = 'fkey-restart'
    restart.hidden = true
    block.append(heading, form, answer, restart)
    document.querySelector('.panel-link')?.after(block)
  }
  byId<HTMLButtonElement>('fkey-press').disabled = !view.enabled || pressing
  drawRestart()
}

function showAnswer(answer: SwapAnswer | { kind: 'wait'; text: string }) {
  const line = document.getElementById('fkey-answer')
  if (!line) return
  line.textContent = answer.text
  line.dataset.kind = answer.kind
}

function drawRestart() {
  const line = document.getElementById('fkey-restart')
  if (!line) return
  const text = restartLine(press, agedNow)
  line.hidden = !text
  line.textContent = text ?? ''
}

/** Sends F once. After a "requested" answer, a second press is answered here and sends nothing. */
async function pressF() {
  if (pressing || !fkeyView(linkState, location.hostname, liveHello, selectedBridge).enabled) return
  if (press) {
    showAnswer(alreadyRequested)
    return
  }
  const input = document.getElementById('fkey-token') as HTMLInputElement | null
  const token = (input?.value ?? '').trim()
  const problem = tokenProblem(token)
  if (problem) {
    showAnswer({ kind: 'refused', text: problem })
    return
  }
  const asked = connection
  const before = agedNow
  pressing = true
  drawFKey()
  showAnswer({ kind: 'wait', text: 'Asking the bridge.' })
  const answer = await sendSwap(fetch, selectedBridge, token)
  // An answer for an earlier connection changes nothing: that connection's reset already
  // cleared pressing, and a press on the new connection may be in flight.
  if (asked !== connection) return
  pressing = false
  if (answer.kind === 'requested') press = { restarts: before?.restarts ?? 0, exe: before?.exe_sha256 ?? null }
  showAnswer(answer)
  drawFKey()
}

document.addEventListener('keydown', (event) => {
  if (!isFKeyPress(event) || !fkeyView(linkState, location.hostname, liveHello, selectedBridge).enabled) return
  event.preventDefault()
  void pressF()
})

function showLink(state: LinkState, note: string, finished = false) {
  linkState = state
  drawGuestDate()
  drawFKey()
  if (stateChip.textContent !== state) stateChip.textContent = state
  stateChip.dataset.state = state
  if (streamNote.textContent !== note) streamNote.textContent = note
  document.body.toggleAttribute('data-stale', finished && Boolean(hello) && state !== 'REPLAY')
  replayButton.textContent = state === 'REPLAY' ? 'Replay again' : 'Replay the recorded bench'
  replayButton.hidden = state === 'CONNECTING' || state === 'LIVE'
  reconnectButton.hidden = !finished || state === 'REPLAY'
}

function reset() {
  cancel()
  hello = undefined
  recorded = false
  ledeReplay.hidden = true
  replayBench = undefined
  connection++
  liveHello = false
  agedNow = undefined
  press = undefined
  pressing = false
  drawFKey()
  replayFile.hidden = true
  hideFault()
  stepList.replaceChildren()
  stepCaption.textContent = ''
  picker.hidden = true
  ledger.hidden = true
  byId('fault-announcement').textContent = ''
  lastGuestDate = undefined
  drawGuestDate()
  watchdog.textContent = 'Watchdog unavailable'
  delete watchdog.dataset.state
  traces.rt.reset()
  traces.aged.reset()
}

/** The card and the line that holds its place swap, so the page below does not jump. */
function hideFault() {
  faultCard.hidden = true
  faultWait.hidden = false
  drawPress(false)
  drawHorizon(undefined)
  byId('aged-build-row').hidden = true
}

/** The recorded F press, in the fault's place until the fault arrives, then as a row on the fault card. */
function drawPress(shown: boolean) {
  const press = shown ? replayBench?.fkey : undefined
  const panel = press && panelPressed(press)
  byId('fault-press-label').textContent = panel ? 'F pressed' : 'Fixed build requested'
  faultWait.textContent = !press ? 'No fault reported so far.' : panel ?
    `F pressed in the live panel. ${press.answer}` : `warpd recorded the request at virtual day ${press.virtualDay}.`
  if (press) faultWait.dataset.kind = 'press'
  else delete faultWait.dataset.kind
  byId('fault-press-row').hidden = !press
  byId('fault-press').textContent = press ? `Virtual day ${press.virtualDay}, before this fault` : ''
}

/** The fixed run's end, from its own log: outcome, exit, binary and event hash. */
function drawHorizon(run: AgedRun | undefined) {
  const card = byId('panel-horizon')
  card.hidden = !run
  if (!run || run.horizonDay === null) return
  byId('horizon-title').textContent = `${run.binary} reached virtual day ${run.horizonDay.toLocaleString('en-US')}`
  byId('horizon-outcome').textContent = `${run.outcome}, ${run.events.toLocaleString('en-US')} events`
  byId('horizon-exit').textContent = String(run.exit)
  byId('horizon-exe').textContent = run.exeSha256
  byId('horizon-hash').textContent = run.eventSha256
}

/** The aged copy's build, named only where a run record for this PID names the binary the frame shows. */
function drawBuild(twin: Twin) {
  const run = replayBench ? agedRun(replayBench, twin.pid) : undefined
  const named = run && run.exeSha256 === twin.exe_sha256 ? run : undefined
  byId('aged-build-row').hidden = !named
  byId('aged-build').textContent = !named ? '' :
    named.build === 'fixed' ? `${named.binary}, the fixed build` : `${named.binary}, with the planted fault`
}

function showFault(fault: Fault) {
  const heading = fault.defect === 'table' ? 'Alarm table full' : 'Counter wrap'
  const title = `${heading} in ventd-${fault.twin}`
  const day = fault.virtual_day.toFixed(6)
  byId('fault-title').textContent = title
  byId('fault-day').textContent = day
  const hash = faultHashRow(fault, recorded)
  byId('fault-hash-label').textContent = hash.label
  byId('fault-hash').textContent = hash.value
  // The stream can carry an uncalibrated forecast interval. The card leaves it out:
  // on the recorded bench both ends equal the fault day, which reads as a claim it is not.
  const announcement = `Planted defect. ${title}. Virtual day ${day}.`
  const status = byId('fault-announcement')
  if (status.textContent !== announcement) status.textContent = announcement
  faultCard.hidden = false
  faultWait.hidden = true
}

function applyEvent(event: PanelEvent) {
  switch (event.type) {
    case 'hello':
      hello = event
      if (event.mode === 'REPLAY') {
        const source = event.source_kind === 'reference-model' ? 'REFERENCE MODEL, not a QNX run' : 'QNX GUEST LOG'
        showLink('REPLAY', `${source}. Illustrative breath traces and process states.`)
        replayFile.textContent = `REPLAY / ${source} / ${event.source_file}`
        replayFile.hidden = false
      } else if (!recorded) {
        liveHello = true
        showLink('LIVE', 'Guest connected.')
      }
      break
    case 'breath':
      traces[event.twin].sample(event.seq, event.value)
      drawSoon()
      break
    case 'twin':
      traces[event.twin].update(event)
      if (event.twin === 'aged') {
        agedNow = event
        drawRestart()
        drawBuild(event)
      }
      break
    case 'fault':
      showFault(event)
      break
    case 'date':
      // A recorded bench holds no date frames, and a replay never shows one.
      lastGuestDate = event.mode === 'REPLAY' || recorded ? undefined : event.guest_date
      drawGuestDate()
      break
    case 'watchdog':
      watchdog.dataset.state = event.state
      watchdog.textContent = `Watchdog ${event.state}`
      break
  }
}

function connect(url: URL, fallBack = false) {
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
    controller.abort()
    window.clearTimeout(deadline)
    if (fallBack && !hello && link.state === 'STREAM LOST') {
      // No bench is running on this machine: show the recorded one.
      void replay()
      return true
    }
    const note = link.state === 'STREAM ERROR' ? 'The bridge sent invalid data. Reconnect to try again.' :
      hello ? 'The bridge went quiet. Showing the last data received.' : 'No guest or mock answered.'
    showLink(link.state, note, true)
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

let benches: Bench[] | undefined
let benchAt = 0

function fact(label: string, value: string) {
  const row = node('div', '')
  row.append(node('dt', label), node('dd', value, 'mono'))
  return row
}

/** The plain record under the traces: who kept its PID, who got a new one. */
function drawLedger(bench: Bench) {
  const told = benchStory(bench)
  const facts = byId('ledger-facts')
  facts.replaceChildren()
  if (told.rt) {
    facts.append(fact('ventd-rt, real time', told.rt.steady ?
      `PID ${told.rt.pid} from first frame to last. Restarts ${told.rt.restarts}.` : `PID ${told.rt.pid}. Its state changed during the bench.`))
  }
  let rtExe: string | null = null
  for (const event of bench.events) {
    if (event.type === 'twin' && event.twin === 'rt') rtExe ??= event.exe_sha256
  }
  if (told.aged) {
    const { before, after } = told.aged
    facts.append(fact('ventd-aged, virtual time', after ?
      `PID ${before.pid}, then PID ${after.pid} after the fault. Restarts ${before.restarts}, then ${after.restarts}.` :
      `PID ${before.pid}. Restarts ${before.restarts}.`))
    if (rtExe && rtExe === before.exe_sha256) facts.append(fact('Binary at the start', `Both copies: SHA-256 prefix ${rtExe}.`))
    if (after && told.aged.newBinary) {
      facts.append(fact('Binary after the restart', `SHA-256 prefix ${before.exe_sha256}, then ${after.exe_sha256}: a different build.`))
    }
  }
  if (told.fault) {
    facts.append(fact('Planted fault', `${told.fault.defect === 'table' ? 'Alarm table full' : 'Counter wrap'} on virtual day ${virtualDay(told.fault)}.`))
  }
  if (told.watchdog.length) facts.append(fact('Watchdog', told.watchdog.join(', then ')))
  if (bench.fkey) {
    const press = bench.fkey
    const panel = panelPressed(press)
    const request = panel ? 'A test browser pressed F in the live panel.' : 'The request was for the fixed build.'
    facts.append(fact(panel ? 'F key' : 'Fixed build request', `${request} warpd recorded it on virtual day ${press.virtualDay}, ` +
      `before the fault. The bench also sent ${press.refused} planted presses without the right token or from inside the guest: ` +
      `all refused. Records: ${panel ? press.panelSource : press.source}.`))
  }
  for (const [number, run] of (bench.agedRuns ?? []).entries()) {
    const end = run.horizonDay !== null ? `reached virtual day ${run.horizonDay.toLocaleString('en-US')}` : `failed on virtual day ${run.endDay}`
    facts.append(fact(`Aged run ${number + 1}`, `${run.binary} (${run.build}), PID ${run.pid}: ${run.outcome}, ${end}, exit ${run.exit}, ` +
      `${run.events.toLocaleString('en-US')} events. Log: ${run.log}.`))
  }
  if (bench.checks) {
    facts.append(fact('Bench checks', `${bench.checks.passed} of ${bench.checks.total} passed, in ${bench.checks.source}.`))
  }
  facts.append(fact('Recorded frames', `REPLAY / QNX GUEST / ${bench.source}`))

  const files = byId('ledger-files')
  files.replaceChildren()
  for (const record of bench.records) {
    const block = node('figure', '', 'ledger-file')
    const pre = node('pre', record.text.trimEnd())
    pre.tabIndex = 0
    block.append(node('figcaption', record.source, 'mono'), pre)
    files.append(block)
  }
  byId('ledger-records').hidden = bench.records.length === 0
  const note = byId('ledger-note')
  note.replaceChildren(node('span', 'A development bench on the QNX 8.0 guest. It is not one of the counted runs. '))
  if (repo) {
    const link = node('a', 'Open the recorded frames')
    link.href = `${repo}/blob/main/${bench.source}`
    note.append(link)
  }
  ledger.hidden = false
}

function drawPicker() {
  if (!benches || benches.length < 2) {
    picker.hidden = true
    return
  }
  picker.replaceChildren(...benches.map((bench, index) => {
    const button = node('button', bench.title, 'button button-small')
    button.type = 'button'
    button.setAttribute('aria-pressed', String(index === benchAt))
    button.addEventListener('click', () => {
      benchAt = index
      void replay()
    })
    return button
  }))
  picker.hidden = false
}

/**
 * Replays the state frames of a recorded bench. The frames are real: PIDs, restart
 * counts, the fault and the watchdog states are exactly what the bridge sent. The
 * breath lines are a picture, because the bench saved no breath samples.
 */
async function replay(fromStep?: number) {
  reset()
  const controller = new AbortController()
  let ticker: number | undefined
  let stepper: number | undefined
  cancel = () => {
    controller.abort()
    window.clearInterval(ticker)
    window.clearTimeout(stepper)
  }
  recorded = true
  showLink('REPLAY', 'Loading the recorded bench.')
  try {
    benches ??= await loadBenches(fetch, controller.signal)
    if (controller.signal.aborted) return
    const bench = benches[benchAt] ?? benches[0]
    replayBench = bench
    const steps = benchSteps(bench)
    ledeReplay.hidden = !(benchAt === 0 && bench.fkey && panelPressed(bench.fkey) && showsRestart(benchStory(bench)) &&
      steps.some((step) => step.kind === 'restart') && steps.at(-1)?.kind === 'horizon' &&
      bench.agedRuns?.at(-1)?.horizonDay === 3652)
    showLink('REPLAY', 'Replay of a recorded run on the QNX 8.0 guest in QEMU. PIDs, restarts, builds, the fault and the watchdog are as recorded. Breath shapes are illustrative.')
    drawPicker()
    drawLedger(bench)

    const wave = [0.13, 0.14, 0.45, 0.83, 0.76, 0.55, 0.28, 0.15]
    let seq = 0
    function sample() {
      const value = wave[seq % wave.length]
      traces.rt.sample(seq, value)
      traces.aged.sample(seq, value)
      seq++
    }
    let applied = -1
    let current = -1
    function show(index: number, announce: boolean) {
      const step = steps[index]
      for (applied += 1; applied <= step.through; applied++) applyEvent(bench.events[applied])
      applied = step.through
      current = index
      drawPress(steps.slice(0, index + 1).some((told) => told.kind === 'press'))
      const ended = step.kind === 'horizon' ? horizonRun(bench, bench.events[step.through]) : undefined
      drawHorizon(ended)
      if (ended?.horizonDay != null) traces.aged.finish(`Reached virtual day ${ended.horizonDay.toLocaleString('en-US')}`)
      for (const [at, item] of Array.from(stepList.children).entries()) {
        item.classList.toggle('done', at < index)
        item.querySelector('button')?.setAttribute('aria-current', at === index ? 'step' : 'false')
      }
      if (announce) byId('step-announcement').textContent = `Step ${index + 1} of ${steps.length}. ${step.title}. ${step.detail}`
      // The row shows numbers and titles. The current step's full words sit under it.
      stepCaption.textContent = `${index + 1}. ${step.title}.${step.detail ? ` ${step.detail}` : ''}`
    }
    function jump(index: number) {
      // Rebuild the state from the first frame, so a jump back is exact.
      window.clearTimeout(stepper)
      traces.rt.reset()
      traces.aged.reset()
      hideFault()
      watchdog.textContent = 'Watchdog unavailable'
      delete watchdog.dataset.state
      applied = -1
      for (let at = 0; at <= index; at++) {
        show(at, at === index)
        for (let fill = 0; fill < 12; fill++) sample()
      }
      traces.rt.draw()
      traces.aged.draw()
    }

    stepList.replaceChildren(...steps.map((step: BenchStep, index) => {
      const item = node('li', '')
      const button = node('button', '', 'panel-step')
      button.type = 'button'
      button.dataset.tone = step.tone
      button.append(node('span', String(index + 1), 'step-number'), node('strong', step.title), node('span', step.detail, 'step-detail'))
      button.addEventListener('click', () => jump(index))
      item.append(button)
      return item
    }))
    if (reducedMotion.matches || fromStep !== undefined) {
      // No motion: open on the last step, with every fact already on screen.
      jump(fromStep ?? steps.length - 1)
      if (reducedMotion.matches) return
    } else {
      show(0, false)
    }
    ticker = window.setInterval(() => {
      sample()
      drawSoon()
    }, 100)
    function advance() {
      if (current >= steps.length - 1) return
      show(current + 1, true)
      stepper = window.setTimeout(advance, stepPause)
    }
    if (fromStep === undefined) stepper = window.setTimeout(advance, stepPause)
  } catch {
    if (controller.signal.aborted) return
    showLink('REPLAY', 'The recorded bench could not be loaded.', true)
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

// A public page opens on the recorded bench and calls no local address until Setup is used.
if (startMode(location.hostname, location.search) === 'live') connect(selectedBridge, true)
else void replay()
