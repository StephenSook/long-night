import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import { evidenceAnchor, formatDay, loadEvidence, sourceLabel, type Entry, type Run, type RunEvent } from './evidence'
import { nightShutter } from './loader'
import { blockOffset, motionPath, rangeMax, stackState, stopTime, timeAtPosition, weekNs } from './replay-model'
import { byId, node } from './shared'

const titles = { table: 'Alarm table', wrap: 'Signed counter', none: 'Fixed build' }
const descriptions = {
  table: 'Old alarms stay in the table until it runs out of room.',
  wrap: 'An uptime counter wraps from positive to negative.',
  none: 'Alarms are freed as they are handled.',
}
type Replay = { entry: Entry; run: Run }
const reduced = matchMedia('(prefers-reduced-motion: reduce)')
const roomy = matchMedia('(min-width: 821px) and (min-height: 680px)')
const shutter = nightShutter()
const number = new Intl.NumberFormat('en-US')

function lastAt(events: RunEvent[], time: bigint): RunEvent | undefined {
  let start = 0
  let end = events.length
  while (start < end) {
    const middle = Math.floor((start + end) / 2)
    if (events[middle].vns <= time) start = middle + 1
    else end = middle
  }
  return start > 0 ? events[start - 1] : undefined
}

function reading(event: RunEvent | undefined): string {
  if (!event) return 'No reading at this point'
  const { used, capacity, tick } = event.detail
  if (typeof used === 'bigint' && typeof capacity === 'bigint') {
    return `${number.format(used)} of ${number.format(capacity)} alarm slots used`
  }
  if (typeof tick === 'bigint') return `Recorded counter ${number.format(tick)}`
  return event.kind
}

function showReplays(replays: Replay[]) {
  gsap.registerPlugin(ScrollTrigger)
  const clock = byId('clock')
  const range = byId<HTMLInputElement>('playhead')
  const play = byId<HTMLButtonElement>('play')
  const stack = byId('stack')
  const announcement = byId('clock-status')
  const cards = byId('defect-grid')
  const timeline = byId('milestones')
  const failedState = byId('state')
  let current = replays[0]
  let time = 0n
  let end = 0n
  let samples: RunEvent[] = []
  let blocks: HTMLElement[] = []
  let markers: { at: bigint; element: HTMLElement; check: HTMLElement }[] = []
  let animation: gsap.core.Tween | undefined
  let lenis: Lenis | undefined
  let cleanupMotion = () => {}
  let fallen = false
  let shownCount = -1
  let runEnded = false

  function render(at: bigint, speak = false, animate = true) {
    time = at < 0n ? 0n : at > end ? end : at
    const run = current.run
    const day = formatDay(time)
    const previousEnd = runEnded
    runEnded = time === end
    const visual = stackState(run, time)
    const state = visual.fallen ? 'Failure detected' : runEnded ? 'Run ended' : 'No failure yet'
    const position = end ? Number(time * BigInt(rangeMax) / end) : 0
    const value = reading(lastAt(samples, time))
    byId('day').textContent = day
    range.value = String(position)
    range.style.setProperty('--progress', `${position / rangeMax * 100}%`)
    range.setAttribute('aria-valuetext', `Virtual day ${day}. ${state}. ${value}.`)
    failedState.textContent = visual.fallen ? '× Failure detected' : `○ ${state}`
    failedState.classList.toggle('failed', visual.fallen)
    byId('reading').textContent = value
    if (shownCount !== visual.count) {
      for (const [index, block] of blocks.entries()) block.hidden = index >= visual.count
      byId('stack-state').textContent = `${visual.count} full virtual ${visual.count === 1 ? 'week' : 'weeks'}`
      if (animate && !reduced.matches && visual.count === shownCount + 1 && visual.count > 0 && !visual.fallen) {
        const block = blocks[visual.count - 1]
        if (block) gsap.fromTo(block, { y: -40, opacity: 0 }, { y: 0, opacity: 1, duration: .6, ease: 'bounce.out', overwrite: true })
      }
      shownCount = visual.count
    }
    if (fallen !== visual.fallen || !animate) {
      stack.classList.toggle('fallen', visual.fallen)
      if (visual.fallen) {
        const count = byId('stack-state')
        if (!count.textContent?.includes('Stack fell')) count.append(' · Stack fell')
      } else {
        byId('stack-state').textContent = `${visual.count} full virtual ${visual.count === 1 ? 'week' : 'weeks'}`
      }
      fallen = visual.fallen
    }
    for (const marker of markers) {
      const hit = time >= marker.at
      if (hit && !marker.element.classList.contains('reached') && animate && !reduced.matches) {
        gsap.fromTo(marker.element, { y: 6 }, { y: 0, duration: .45, ease: 'back.out(2.2)', overwrite: true })
      }
      marker.element.classList.toggle('reached', hit)
      marker.check.hidden = !hit
    }
    if (speak || (runEnded && !previousEnd)) {
      announcement.textContent = `Virtual day ${day}. ${state}. ${value}.`
    }
  }

  function pause() {
    animation?.kill()
    animation = undefined
    play.textContent = 'Play'
  }

  function seek(at: bigint, speak = true) {
    pause()
    // Stop a wheel gesture still settling before applying a keyboard or pointer seek.
    if (lenis) lenis.scrollTo(lenis.actualScroll, { immediate: true })
    render(at, speak)
  }

  function activate(replay: Replay, selectedByUser = false) {
    pause()
    current = replay
    const { entry, run } = replay
    end = stopTime(run)
    samples = run.events.filter((event) => event.vns <= end &&
      (run.case === 'wrap' ? event.kind === 'read' && typeof event.detail.tick === 'bigint' : event.kind === 'table_used'))
    const source = sourceLabel(entry.source)
    byId('clock-source').textContent = source
    byId('clock-case').textContent = `${titles[run.case]} · PLANTED`
    byId('start-day').textContent = formatDay(0n)
    byId('end-day').textContent = formatDay(end)
    timeline.replaceChildren()
    markers = []
    const start = samples[0]
    const middle = samples.length > 2 ?
      (run.case === 'wrap' ? samples.at(-2) : samples[Math.floor(samples.length / 2)]) : undefined
    function milestone(at: bigint, heading: string, detail: string) {
      const li = node('li', '')
      const button = node('button', '', 'milestone')
      button.type = 'button'
      const date = node('span', `Day ${formatDay(at)}`, 'mono milestone-day')
      const check = node('span', '✓ Reached', 'milestone-check')
      check.hidden = true
      date.append(check)
      button.append(date, node('strong', heading), node('span', detail))
      button.addEventListener('click', () => seek(at))
      li.append(button)
      timeline.append(li)
      markers.push({ at, element: li, check })
    }
    milestone(0n, 'Run starts', start?.vns === 0n ? reading(start) : 'Clock starts at zero')
    if (middle && middle !== start && middle.vns < end) {
      milestone(middle.vns, run.case === 'wrap' ? 'Before the wrap' : 'Alarm table grows', reading(middle))
    }
    milestone(end, run.failure === null ? 'Run ends' : 'Planted failure', reading(lastAt(samples, end)))
    const total = Number(end / weekNs)
    blocks = Array.from({ length: total }, (_, index) => {
      const block = node('span', '', 'block')
      const offset = blockOffset(run.id, index)
      block.style.setProperty('--offset', `${offset}px`)
      block.style.setProperty('--fall-x', `${offset * 6 + (index % 4) * 8}px`)
      block.style.setProperty('--fall-y', `${index * 4}px`)
      block.style.setProperty('--angle', `${offset * 6 + 12}deg`)
      return block
    })
    stack.replaceChildren(...blocks)
    const ticks = byId('week-ticks')
    ticks.replaceChildren()
    for (let at = weekNs; at < end; at += weekNs) {
      const tick = node('i', '')
      tick.style.left = `${Number(at * 10_000n / end) / 100}%`
      ticks.append(tick)
    }
    for (const button of cards.querySelectorAll('button')) {
      const selected = button.dataset.run === run.id
      button.setAttribute('aria-pressed', String(selected))
      if (selected && selectedByUser && !reduced.matches) {
        gsap.fromTo(button.querySelector('.stamp'), { scale: 2.6, rotation: -26, opacity: 0 },
          { scale: 1, rotation: -8, opacity: 1, duration: .5, ease: 'back.out(3)', clearProps: 'all' })
      }
    }
    const receipt = byId('receipt-card')
    const fields = node('dl', '')
    const outcome = run.failure === null ? 'No failure recorded' : `Day ${formatDay(run.failure)}`
    for (const [label, value] of [['Run ID', run.id], ['Event hash (SHA-256)', run.digest], ['Failure day', outcome]]) {
      fields.append(node('dt', label), node('dd', value, 'mono'))
    }
    const link = node('a', 'Check this run')
    link.href = `/evidence#${evidenceAnchor(entry)}`
    receipt.replaceChildren(node('p', source, 'source mono'), fields, link)
    shownCount = -1
    runEnded = false
    render(0n, false, false)
    if (selectedByUser) byId('defect-status').textContent = `${titles[run.case]} selected. ${source}.`
  }

  for (const replay of replays) {
    const { entry, run } = replay
    const button = node('button', '', 'defect-card')
    button.type = 'button'
    button.dataset.run = run.id
    const flag = run.case === 'none' ? 'CONTROL' : 'PLANTED'
    const day = run.failure === null ? 'No failure recorded' : `Day ${formatDay(run.failure)}`
    button.append(
      node('span', flag, 'flag mono'), node('strong', titles[run.case]), node('span', descriptions[run.case]),
      node('span', day, 'defect-day mono'), node('span', sourceLabel(entry.source), 'defect-source mono'),
      node('span', '✓ Selected', 'stamp mono'),
    )
    button.addEventListener('click', () => activate(replay, true))
    cards.append(button)
  }
  activate(current)

  range.addEventListener('input', () => {
    seek(timeAtPosition(end, range.valueAsNumber), false)
  })
  range.addEventListener('keydown', (event) => {
    const backward = event.key === 'ArrowLeft' || event.key === 'ArrowDown' || event.key === 'PageDown'
    const forward = event.key === 'ArrowRight' || event.key === 'ArrowUp' || event.key === 'PageUp'
    if (!backward && !forward && event.key !== 'Home' && event.key !== 'End') return
    event.preventDefault()
    const target = backward ? time - weekNs : forward ? time + weekNs : event.key === 'Home' ? 0n : end
    seek(target)
  })
  for (const [id, target] of [
    ['prev', () => time - weekNs], ['next', () => time + weekNs], ['jump', () => end],
  ] as const) {
    byId(id).addEventListener('click', () => seek(target()))
  }
  play.addEventListener('click', () => {
    if (animation) {
      pause()
      return
    }
    if (lenis) lenis.scrollTo(lenis.actualScroll, { immediate: true })
    if (reduced.matches) {
      render(end, true, false)
      return
    }
    const start = end && time < end ? Number(time * BigInt(rangeMax) / end) : 0
    const cursor = { position: start }
    play.textContent = 'Pause'
    animation = gsap.to(cursor, {
      position: rangeMax,
      duration: Math.max(.5, 13 * (1 - start / rangeMax)),
      ease: 'none',
      onUpdate: () => render(timeAtPosition(end, cursor.position)),
      onComplete: () => {
        animation = undefined
        play.textContent = 'Play'
      },
    })
  })

  function setMotion() {
    cleanupMotion()
    pause()
    gsap.killTweensOf([...blocks, ...markers.map((marker) => marker.element), ...cards.querySelectorAll('.stamp')])
    gsap.set([...blocks, ...markers.map((marker) => marker.element), ...cards.querySelectorAll('.stamp')], { clearProps: 'transform,opacity' })
    const path = motionPath(reduced.matches, roomy.matches)
    document.documentElement.dataset.motion = path
    render(time, false, false)
    if (path !== 'pinned') return

    const smooth = new Lenis({ autoRaf: false, lerp: .1, anchors: false })
    lenis = smooth
    const frame = (seconds: number) => smooth.raf(seconds * 1000)
    gsap.ticker.add(frame)
    gsap.ticker.lagSmoothing(500, 33)
    smooth.on('scroll', ScrollTrigger.update)
    const pin = ScrollTrigger.create({
      trigger: byId('run'),
      pin: byId('clock-pin'),
      start: 'top top',
      end: '+=160%',
      anticipatePin: 1,
      onUpdate(self) {
        if (!animation) render(timeAtPosition(end, self.progress * rangeMax))
      },
    })
    cleanupMotion = () => {
      pin.kill()
      smooth.destroy()
      lenis = undefined
      gsap.ticker.remove(frame)
    }
  }

  // Measure the pin only once the replay is visible.
  clock.hidden = false
  byId('run-error').hidden = true
  for (const query of [roomy, reduced]) query.addEventListener('change', setMotion)
  setMotion()
  void document.fonts.ready.then(() => ScrollTrigger.refresh())

  for (const link of document.querySelectorAll<HTMLAnchorElement>('a[href="#run"]')) {
    link.addEventListener('click', (event) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
      event.preventDefault()
      if (location.hash !== '#run') history.pushState(null, '', '#run')
      byId('run-heading').focus({ preventScroll: true })
      if (lenis) lenis.scrollTo(byId('run'))
      else byId('run').scrollIntoView()
    })
  }
  if (location.hash === '#defects' || location.hash === '#receipt' || location.hash === '#run') {
    document.getElementById(location.hash.slice(1))?.scrollIntoView()
  }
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
      const note = node('p', 'Some logs could not load. Check the evidence for details.', 'load-note')
      byId('defects').append(note)
    }
    await shutter.done(!failed)
  } catch {
    byId('run-error').textContent = 'Replay unavailable. Check the evidence for details.'
    byId('receipt-card').textContent = 'Run receipt unavailable.'
    byId('defects').hidden = true
    await shutter.done(false)
  }
}
void start()
