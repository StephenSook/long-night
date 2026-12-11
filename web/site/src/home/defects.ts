import { formatDay, replayLabel } from '../evidence'
import { byId, node } from '../shared'
import { defectArt } from './art'
import type { Player, Replay, View } from './player'
import { descriptions, titles } from './words'

/** One card per planted defect. Picking a card re-aims every scene below and above it. */
export function defectsView(player: Player, reduced: MediaQueryList): View {
  const grid = byId('defect-grid')
  const buttons = new Map<Replay, HTMLButtonElement>()

  function load(replays: Replay[]) {
    buttons.clear()
    grid.replaceChildren()
    for (const replay of replays) card(replay)
  }

  function card(replay: Replay) {
    const { entry, run } = replay
    const button = node('button', '', 'defect-card')
    button.type = 'button'
    button.dataset.case = run.case
    const art = node('span', '', 'defect-art')
    art.append(defectArt(run.case))
    const body = node('span', '', 'defect-body')
    const source = node('span', replayLabel(entry.source), 'pill source')
    source.dataset.source = entry.source
    // Six places, so the guest day and the model day never read as the same number.
    const day = run.failure === null ? 'No failure recorded' : `Breaks on day ${formatDay(run.failure, 6)}`
    body.append(
      node('span', run.case === 'none' ? 'Control' : 'Planted defect', 'pill pill-ink'),
      node('h3', titles[run.case]),
      node('p', descriptions[run.case]),
      node('span', day, 'defect-day mono'),
      source,
      node('span', 'Pick this one', 'pick'),
    )
    const stamp = node('span', 'This one', 'stamp')
    stamp.setAttribute('aria-hidden', 'true')
    button.append(art, body, stamp)
    button.addEventListener('click', () => player.activate(replay, true))
    buttons.set(replay, button)
    grid.append(button)
  }

  load(player.replays)

  return {
    load,
    activate(replay, byUser) {
      for (const [candidate, button] of buttons) {
        const selected = candidate === replay
        button.setAttribute('aria-pressed', String(selected))
        const pick = button.querySelector('.pick')
        if (pick) pick.textContent = selected ? '✓ Picked' : 'Pick this one'
        if (!selected || !byUser || reduced.matches) continue
        button.querySelector('.stamp')?.animate([
          { transform: 'rotate(-26deg) scale(2.6)', opacity: 0 },
          { transform: 'rotate(-8deg) scale(1)', opacity: 1 },
        ], { duration: 500, easing: 'cubic-bezier(.34, 1.56, .64, 1)' })
        byId('after-pick').animate([
          { transform: 'translateY(12px)', opacity: 0 },
          { transform: 'none', opacity: 1 },
        ], { duration: 400, delay: 250, easing: 'cubic-bezier(.22, 1, .36, 1)', fill: 'backwards' })
      }
      if (byUser) {
        byId('defect-status').textContent =
          `${titles[replay.run.case]} selected. ${replayLabel(replay.entry.source)}. The clock, the stack and the receipt now show this run.`
      }
    },
    render() {},
  }
}
