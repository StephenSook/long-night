import { formatDay, replayLabel } from '../evidence'
import { milestones, rangeMax, timeAtPosition, weekNs } from '../replay-model'
import { byId, node } from '../shared'
import type { Frame, Player, RenderOptions, Replay, View } from './player'
import { fill, milestoneTitle, reading, titles } from './words'

interface Marker {
  at: bigint
  item: HTMLElement
}

const ledes = {
  'qnx-guest': 'This replays a log recorded on the QNX 8.0 guest. The page sets the pace. The log sets the failure day.',
  'reference-model': 'This replays the host reference model, not a QNX run. The page sets the pace.',
}

const states = {
  failed: { word: 'Failure detected', icon: '×' },
  ended: { word: 'Run ended', icon: '■' },
  running: { word: 'No failure yet', icon: '•' },
}

/** The pinned scene: the machine's screen, the moon playhead and the milestone cards. */
export function clockView(player: Player): View {
  const range = byId<HTMLInputElement>('playhead')
  const play = byId<HTMLButtonElement>('play')
  const machine = byId('machine')
  const screen = byId('screen')
  const state = byId('state')
  const gauge = byId('gauge')
  const list = byId('milestones')
  const announcement = byId('clock-status')
  let markers: Marker[] = []
  let wasFallen = false

  range.addEventListener('input', () => player.seek(timeAtPosition(player.end, range.valueAsNumber), false))
  range.addEventListener('keydown', (event) => {
    const backward = event.key === 'ArrowLeft' || event.key === 'ArrowDown' || event.key === 'PageDown'
    const forward = event.key === 'ArrowRight' || event.key === 'ArrowUp' || event.key === 'PageUp'
    if (!backward && !forward && event.key !== 'Home' && event.key !== 'End') return
    event.preventDefault()
    if (backward) player.step(-1)
    else if (forward) player.step(1)
    else player.seek(event.key === 'Home' ? 0n : player.end)
  })
  byId('prev').addEventListener('click', () => player.step(-1))
  byId('next').addEventListener('click', () => player.step(1))
  byId('jump').addEventListener('click', () => player.seek(player.end))
  play.addEventListener('click', () => player.toggle())
  player.onPlayState = (playing) => {
    play.textContent = playing ? 'Pause' : 'Play'
  }
  machine.addEventListener('animationend', () => machine.classList.remove('shake'))

  function activate({ entry, run }: Replay) {
    const end = player.end
    const source = byId('clock-source')
    source.textContent = replayLabel(entry.source)
    source.dataset.source = entry.source
    byId('clock-lede').textContent = ledes[entry.source]
    byId('clock-case').textContent = `${titles[run.case]} · planted defect`
    byId('start-day').textContent = `Day ${formatDay(0n)}`
    byId('end-day').textContent = `Day ${formatDay(end)}`

    markers = milestones(run).map((milestone, index, all) => {
      const item = node('li', '')
      const button = node('button', '', 'milestone')
      button.type = 'button'
      const text = node('span', '', 'milestone-text')
      text.append(node('strong', milestoneTitle(run, milestone)), node('span', reading(milestone.sample)))
      const failed = index === all.length - 1 && run.failure !== null
      // The failure row is red: it gets a cross and its own word, never a tick.
      const check = node('span', failed ? '× Failed here' : '✓ Reached', 'milestone-check')
      button.append(node('span', `Day ${formatDay(milestone.at, failed ? 6 : 2)}`, 'mono milestone-day'), text, check)
      button.addEventListener('click', () => player.seek(milestone.at))
      if (failed) item.classList.add('last-failed')
      item.append(button)
      return { at: milestone.at, item }
    })
    list.replaceChildren(...markers.map((marker) => marker.item))

    const ticks = byId('week-ticks')
    ticks.replaceChildren()
    for (let at = weekNs; at < end; at += weekNs) {
      const tick = node('i', '')
      tick.style.left = `${Number(at * 10_000n / end) / 100}%`
      ticks.append(tick)
    }
    wasFallen = false
  }

  function render(frame: Frame, { animate, announce }: RenderOptions) {
    const day = formatDay(frame.time)
    const key = frame.fallen ? 'failed' : frame.ended ? 'ended' : 'running'
    const value = reading(frame.sample)
    const share = fill(frame.sample)
    byId('day').textContent = day
    byId('weeks').textContent = `${frame.weeks} full ${frame.weeks === 1 ? 'week' : 'weeks'}`
    byId('state-icon').textContent = states[key].icon
    byId('state-word').textContent = states[key].word
    state.dataset.state = key
    byId('reading').textContent = value
    gauge.hidden = share === undefined
    if (share !== undefined) byId('gauge-fill').style.width = `${share * 100}%`
    screen.classList.toggle('failed', frame.fallen)
    if (frame.fallen && !wasFallen && animate) machine.classList.add('shake')
    wasFallen = frame.fallen

    range.value = String(frame.position)
    range.style.setProperty('--progress', `${frame.position / rangeMax * 100}%`)
    range.setAttribute('aria-valuetext', `Virtual day ${day}. ${states[key].word}. ${value}.`)

    for (const marker of markers) {
      const hit = frame.time >= marker.at
      if (hit && !marker.item.classList.contains('reached') && animate) {
        marker.item.animate([{ transform: 'translateY(8px) scale(.94)' }, { transform: 'none' }],
          { duration: 450, easing: 'cubic-bezier(.34, 1.56, .64, 1)' })
      }
      marker.item.classList.toggle('reached', hit)
    }
    if (announce) announcement.textContent = `Virtual day ${day}. ${states[key].word}. ${value}.`
  }

  return { activate, render }
}
