import './styles/home.css'
import { loadEvidence } from './evidence'
import { clockView } from './home/clock'
import { defectsView } from './home/defects'
import { setupMotion } from './home/motion'
import { Player, type Replay } from './home/player'
import { receiptView } from './home/receipt'
import { stackView } from './home/stack'
import { nightShutter } from './loader'
import { byId, node } from './shared'

const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const roomy = matchMedia('(min-width: 821px) and (min-height: 700px)')
const shutter = nightShutter()

function showReplays(replays: Replay[]) {
  const player = new Player(replays, reduced)
  const stack = stackView(player, reduced)
  player.add(clockView(player))
  player.add(defectsView(player, reduced))
  player.add(stack)
  player.add(receiptView(reduced))
  player.activate(replays[0])

  // Measure the pin only once the replay is visible.
  byId('clock').hidden = false
  byId('run-error').hidden = true
  setupMotion(player, reduced, roomy, (id) => {
    if (id === 'stack' && !player.playing) stack.demo()
  })
}

async function start() {
  try {
    const rows = await loadEvidence(shutter.transferred)
    const replays = rows.flatMap(({ entry, run }) =>
      entry.replay && run && run.outcome !== 'VOID' && run.case !== 'none' && run.failure !== null ?
        [{ entry, run }] : [])
    if (!replays.length) throw new Error('No verified replay')
    showReplays(replays)
    const failed = rows.some((row) => row.error)
    if (failed) {
      byId('defects').querySelector('.frame')?.append(
        node('p', 'Some logs could not load. Check the evidence page for details.', 'load-note'))
    }
    await shutter.done(!failed)
  } catch {
    byId('run-error').textContent = 'Replay unavailable. Check the evidence page for details.'
    byId('receipt-card').textContent = 'Run receipt unavailable.'
    for (const id of ['defects', 'stack']) byId(id).hidden = true
    await shutter.done(false)
  }
}
void start()
