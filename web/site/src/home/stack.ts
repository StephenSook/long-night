import { formatDay, replayLabel } from '../evidence'
import { blockOffset, blockSlot, fallenPose, weekNs, weeksPerColumn } from '../replay-model'
import { byId, node } from '../shared'
import type { Frame, Player, RenderOptions, Replay, View } from './player'
import { failureLine, failureWords } from './words'

const fills = ['var(--lamp)', 'var(--moon)', 'var(--dusk)', 'var(--paper)']

/**
 * Days stack up: one block per full virtual week, four weeks to a column.
 * The data decides when the stack falls, and the run ID decides how.
 */
export function stackView(player: Player, reduced: MediaQueryList): View & { demo(): void } {
  const stack = byId('stack-blocks')
  const stage = byId('stack-stage')
  const sign = byId('stack-sign')
  const state = byId('stack-state')
  const status = byId('stack-status')
  const again = byId<HTMLButtonElement>('restack')
  let blocks: HTMLElement[] = []
  let shown = -1
  let wasFallen = false
  let waiting = true
  let inView = false

  function demo() {
    waiting = false
    player.play(true, 'demo')
  }
  function label() {
    again.textContent = reduced.matches ? 'Show the failure day' : 'Stack again'
  }
  label()
  reduced.addEventListener('change', label)
  again.addEventListener('click', demo)
  // Like the reference's idle demo: the stack plays once when it first comes into view.
  new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting
    if (inView && waiting && !player.playing) demo()
  }, { threshold: .6 }).observe(stage)

  function activate({ entry, run }: Replay, byUser: boolean) {
    const total = Number(player.end / weekNs)
    const source = byId('stack-source')
    source.textContent = replayLabel(entry.source)
    source.dataset.source = entry.source
    stack.style.setProperty('--cols', String(Math.max(1, Math.ceil(total / weeksPerColumn))))
    stack.classList.remove('fallen')
    blocks = Array.from({ length: total }, (_, index) => {
      const block = node('span', String(index + 1), 'block pending')
      const { column, row } = blockSlot(index)
      const pose = fallenPose(run.id, index)
      block.style.setProperty('--col', String(column))
      block.style.setProperty('--row', String(row))
      block.style.setProperty('--jit', `${blockOffset(run.id, index) / 2}px`)
      block.style.setProperty('--fx', String(pose.shift))
      block.style.setProperty('--mag', `${Math.abs(pose.turn)}deg`)
      block.style.setProperty('--sign', pose.turn < 0 ? '-1' : '1')
      block.style.setProperty('--layer', String(pose.layer))
      block.style.setProperty('--fill', fills[column % fills.length])
      return block
    })
    // An outline waits in every place a week will land, so the stage is never an empty box.
    const slots = blocks.map((block) => {
      const slot = node('span', '', 'slot')
      for (const name of ['--col', '--row']) slot.style.setProperty(name, block.style.getPropertyValue(name))
      return slot
    })
    stack.replaceChildren(...slots, ...blocks)
    sign.textContent = run.failure === null ? '' : `× Day ${formatDay(run.failure)}`
    byId('stack-goal').textContent = run.failure === null ? `${total} full virtual weeks in this run` :
      `${total} full virtual weeks, then day ${formatDay(run.failure)}`
    shown = -1
    wasFallen = false
    if (byUser) {
      waiting = true
      // The picked run plays as soon as the stack is on screen.
      if (inView) queueMicrotask(demo)
    }
  }

  function render(frame: Frame, { animate }: RenderOptions) {
    const { run } = frame.replay
    if (!animate) stack.classList.add('still')
    if (shown !== frame.weeks) {
      for (const [index, block] of blocks.entries()) block.classList.toggle('pending', index >= frame.weeks)
      shown = frame.weeks
    }
    stack.classList.toggle('fallen', frame.fallen)
    sign.classList.toggle('show', frame.fallen)
    const weeks = `${frame.weeks} full virtual ${frame.weeks === 1 ? 'week' : 'weeks'}`
    state.dataset.state = frame.fallen ? 'fallen' : 'standing'
    state.textContent = frame.fallen ? `× ${failureLine(run)} The stack fell after ${weeks}.` : `○ ${weeks}. No failure yet.`
    if (frame.fallen !== wasFallen) {
      status.textContent = frame.fallen ?
        `Day ${formatDay(frame.time)}: ${failureWords[run.case]} The stack fell after ${weeks}.` : 'The stack is standing again.'
      wasFallen = frame.fallen
    }
    if (!animate) {
      // Skip the landing and falling motion for this frame only.
      void stack.offsetWidth
      stack.classList.remove('still')
    }
  }

  return { activate, render, demo }
}
