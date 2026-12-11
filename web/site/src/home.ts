import './styles/home.css'
import { loadBenches } from './bench'
import { loadEvidence, loadGuestPack, otherSource, sourceLabel, type Loaded, type Source } from './evidence'
import { clockView } from './home/clock'
import { defectsView } from './home/defects'
import { setupMotion } from './home/motion'
import { Player, replaysFrom, type Replay } from './home/player'
import { receiptView } from './home/receipt'
import { stackView } from './home/stack'
import { twinsView } from './home/twins'
import { nightShutter } from './loader'
import { byId, node } from './shared'

const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const roomy = matchMedia('(min-width: 821px) and (min-height: 700px)')
const shutter = nightShutter()

function showReplays(sources: Partial<Record<Source, Replay[]>>, first: Source) {
  let source = first
  const replays = sources[first] ?? []
  const player = new Player(replays, reduced)
  const stack = stackView(player, reduced)
  const receipt = receiptView(reduced)
  const twins = twinsView()
  player.add(clockView(player))
  player.add(defectsView(player, reduced))
  player.add(stack)
  player.add(receipt)
  player.add(twins)
  player.activate(replays[0])

  // Measure the pin only once the replay is visible.
  byId('clock').hidden = false
  byId('run-error').hidden = true
  setupMotion(player, reduced, roomy, (id) => {
    if (id === 'stack' && !player.playing) stack.demo()
  })

  const toggle = byId<HTMLButtonElement>('source-toggle')
  const labels: Record<Source, string> = {
    'qnx-guest': 'Switch to the host model',
    'reference-model': 'Back to the QNX guest log',
  }
  function offer() {
    // The button holds its place from the start and wakes when the other source has loaded.
    const ready = Boolean(sources[otherSource(source)]?.length)
    toggle.disabled = !ready
    toggle.dataset.state = ready ? 'shown' : 'waiting'
    toggle.textContent = labels[source]
  }
  toggle.addEventListener('click', () => {
    const next = sources[otherSource(source)]
    if (!next?.length) return
    source = otherSource(source)
    player.load(next, true)
    offer()
    byId('source-status').textContent = `Now showing: ${sourceLabel(source)}. The clock, the cards, the stack and the receipt changed.`
  })

  return {
    addSource(kind: Source, more: Replay[]) {
      sources[kind] = more
      offer()
    },
    compareModel(model: Replay[]) {
      for (const replay of sources['qnx-guest'] ?? []) {
        const twin = model.find((candidate) => candidate.run.case === replay.run.case)
        if (twin) replay.modelMatch = twin.run.digest === replay.run.digest
      }
      receipt.refresh()
    },
    twins,
    refresh: () => player.refresh(),
  }
}

function unavailable() {
  byId('run-error').textContent = 'Replay unavailable. Check the evidence page for details.'
  byId('receipt-card').textContent = 'Run receipt unavailable.'
  for (const id of ['defects', 'stack']) byId(id).hidden = true
}

async function start() {
  // The counted QNX guest logs come first. The host model is fetched after the page is up.
  let guestRows: Loaded[] = []
  try {
    guestRows = await loadGuestPack(['table', 'wrap'], shutter.transferred)
  } catch {
    shutter.transferred(false)
  }
  const guest = replaysFrom(guestRows)
  const failed = !guest.length || guestRows.some((row) => row.error)
  let home: ReturnType<typeof showReplays> | undefined
  if (guest.length) home = showReplays({ 'qnx-guest': guest }, 'qnx-guest')
  if (failed && guest.length) {
    byId('defects').querySelector('.frame')?.append(
      node('p', 'Some logs could not load. Check the evidence page for details.', 'load-note'))
  }
  if (guest.length) void shutter.done(!failed)

  void loadBenches().then((benches) => {
    home?.twins.setBench(benches[0])
    // Draw the twins at the current moment. Without this they wait for the playhead to move.
    home?.refresh()
  }, () => home?.twins.unavailable())

  try {
    const model = replaysFrom(await loadEvidence())
    if (home) {
      if (model.length) home.addSource('reference-model', model)
      home.compareModel(model)
    } else if (model.length) {
      // No guest log verified. The model replay says what it is on every label.
      showReplays({ 'reference-model': model }, 'reference-model')
      await shutter.done(false)
    } else {
      throw new Error('No verified replay')
    }
  } catch {
    if (!home) {
      unavailable()
      await shutter.done(false)
    }
  }
}
void start()
