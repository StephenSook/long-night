import { benchStory, showsRestart, virtualDay, type Bench, type BenchStory } from '../bench'
import { formatDay } from '../evidence'
import { rangeMax } from '../replay-model'
import { byId } from '../shared'
import type { Frame, RenderOptions, Replay, View } from './player'

const space = 'http://www.w3.org/2000/svg'
const period = 'h8c4 0 6-3 9-9 4-8 8-11 14-10l5 1c5 1 5 14 10 18h14'
const periods = 5
const told = ' The aged copy stopped. In the recorded bench, SLM restarted it and the real-time copy kept its PID with zero restarts.'
/** How long the aged copy reads STOPPED before the restart stamp and ALIVE replace it. A state change, not motion. */
const restartDelayMs = 1200

/** One breath line: five breaths drawn, four in view, so it can slide by one breath without a seam. */
function line(host: Element): SVGSVGElement {
  const svg = document.createElementNS(space, 'svg')
  svg.setAttribute('viewBox', `0 0 ${periods * 60} 30`)
  svg.setAttribute('preserveAspectRatio', 'none')
  svg.setAttribute('focusable', 'false')
  const wave = document.createElementNS(space, 'path')
  wave.setAttribute('class', 'twin-wave')
  wave.setAttribute('d', 'M0 25' + period.repeat(periods))
  svg.append(wave)
  host.replaceChildren(svg)
  return svg
}

/**
 * Two breath lines under the clock. The real-time line always moves. The aged line
 * moves only when virtual time moves, and goes flat on the failure day.
 *
 * The lines are a picture, not samples. The states come from a recorded bench on the
 * QNX guest, and they are shown only for a run that fails with that bench's defect on
 * that bench's virtual day.
 */
export function twinsView(): View & { setBench(bench: Bench): void; unavailable(): void } {
  const box = byId('twins')
  const note = byId('twins-note')
  const facts = byId('twins-facts')
  const aged = byId('twin-aged')
  const agedChip = byId('twin-aged-chip')
  const rtChip = byId('twin-rt-chip')
  const stamp = byId('twin-stamp')
  const status = byId('clock-status')
  line(byId('twin-rt').querySelector('.twin-line') as Element)
  const agedLine = line(aged.querySelector('.twin-line') as Element)
  let story: BenchStory | undefined
  let current: Replay | undefined
  let matched = false
  let wasFallen = false
  // On the failure day the aged copy first reads STOPPED. After restartDelayMs it reads ALIVE beside the restart stamp,
  // the order the bench recorded: the fault, then SLM's restart.
  let restarted = false
  let restartTimer = 0

  function paintAged(down: boolean) {
    aged.classList.toggle('flat', down)
    agedChip.textContent = down ? '× STOPPED' : '● ALIVE'
    agedChip.dataset.state = down ? 'STOPPED' : 'ALIVE'
    stamp.classList.toggle('show', restarted)
  }
  function clearRestart() {
    window.clearTimeout(restartTimer)
    restartTimer = 0
    restarted = false
  }

  function match() {
    const fault = story?.fault
    const run = current?.run
    // Bench states sit only beside a QNX guest log. The host model can reach the same day and still gets none.
    const guest = current?.entry.source === 'qnx-guest'
    matched = Boolean(guest && story && fault && run && run.failure !== null && showsRestart(story) &&
      run.case === fault.defect && formatDay(run.failure, 6) === virtualDay(fault))
    // Until the bench record arrives the strip holds its room, so the screen does not jump.
    box.dataset.state = !story ? 'waiting' : matched ? 'shown' : 'none'
    note.dataset.state = story ? 'shown' : 'waiting'
    if (!story) return
    if (!matched) {
      facts.textContent = guest ?
        'The twin bench was recorded with the alarm-table defect. Pick that card to see both copies.' :
        'The twin lines belong to the QNX guest log. Switch back to see both copies.'
      return
    }
    const before = story.aged?.before
    const after = story.aged?.after
    // Two recordings share this screen. The hash is claimed only when the bench sent the same one as the run shown.
    const same = fault?.receipt_sha256 === run?.digest ? ' with the same event hash' : ''
    facts.textContent = `The day and the slots replay a counted run. The two lines replay a separate bench${same}. ` +
      `Aged PID ${before?.pid} to ${after?.pid}, restarts ${after?.restarts}. ` +
      `Real-time PID ${story.rt?.pid}, restarts ${story.rt?.restarts}. Line shapes are illustrative.`
  }

  return {
    setBench(bench: Bench) {
      story = benchStory(bench)
      match()
      wasFallen = false
      clearRestart()
      stamp.classList.remove('show')
    },
    /** The bench record did not load: give the room back and say nothing about the twins. */
    unavailable() {
      box.dataset.state = 'none'
      note.dataset.state = 'none'
    },
    activate(replay: Replay) {
      current = replay
      wasFallen = false
      clearRestart()
      stamp.classList.remove('show')
      // A new run or source starts clean: the last run's restart line must not stay with it.
      if (status.textContent?.endsWith(told)) status.textContent = status.textContent.slice(0, -told.length)
      match()
    },
    render(frame: Frame, { animate }: RenderOptions) {
      if (!matched) return
      // Nine breaths across the run: enough to see the line move, slow enough to read.
      const turns = frame.position / rangeMax * 9
      agedLine.style.transform = `translateX(${-(turns % 1) * 100 / periods}%)`
      aged.classList.toggle('still', !animate)
      rtChip.textContent = '● ALIVE'
      rtChip.dataset.state = 'ALIVE'
      if (!frame.fallen) clearRestart()
      else if (!restarted && !restartTimer) {
        restartTimer = window.setTimeout(() => {
          restartTimer = 0
          restarted = true
          paintAged(false)
        }, restartDelayMs)
      }
      paintAged(frame.fallen && !restarted)
      // Said once per arrival at the failure day, after the clock's own line.
      if (frame.fallen && !wasFallen && !status.textContent?.endsWith(told)) status.textContent += told
      wasFallen = frame.fallen
    },
  }
}
