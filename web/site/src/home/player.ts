import { gsap } from 'gsap'
import { passesWindow, type Entry, type Loaded, type Run, type RunEvent } from '../evidence'
import { lastAt, positionAtTime, rangeMax, samples, stackState, stopTime, timeAtPosition, weekNs } from '../replay-model'

export interface Replay {
  entry: Entry
  run: Run
  /** For a counted guest case: how many of its runs verified, and how many distinct event hashes they hold. */
  group?: { runs: number; hashes: number }
  /** Set once the host model log is loaded: true when it holds the same event hash as this run. */
  modelMatch?: boolean
}
/** The runs Home can replay: planted failures that verified, one per defect. */
export function replaysFrom(rows: Loaded[]): Replay[] {
  return rows.flatMap((row): Replay[] => {
    const { entry, run } = row
    if (!entry.replay || !run || !passesWindow(run) || run.case === 'none' || run.failure === null) return []
    if (entry.source !== 'qnx-guest') return [{ entry, run }]
    const siblings = rows.filter((other) => other.entry.source === 'qnx-guest' && other.run?.case === run.case && passesWindow(other.run))
    return [{ entry, run, group: { runs: siblings.length, hashes: new Set(siblings.map((other) => other.run?.digest)).size } }]
  })
}

/** One moment of the selected run. Every view draws from this. */
export interface Frame {
  replay: Replay
  time: bigint
  end: bigint
  position: number
  ended: boolean
  fallen: boolean
  weeks: number
  sample: RunEvent | undefined
}
/** What moved the playhead: page scroll, the clock's own controls, the stack demo, or a new run. */
export type Source = 'scroll' | 'play' | 'seek' | 'demo' | 'reset'
export interface RenderOptions {
  animate: boolean
  announce: boolean
  source: Source
}
export interface View {
  /** A new set of runs to choose from, for example after the source toggle. */
  load?(replays: Replay[]): void
  activate?(replay: Replay, byUser: boolean): void
  render(frame: Frame, options: RenderOptions): void
}

const playSeconds = 11

/** Holds the selected run and the playhead. Scroll, Play and the controls all move it. */
export class Player {
  current: Replay
  time = 0n
  end = 0n
  /** Called after each move so the scroll position can follow the playhead. */
  onMove: (source: Source) => void = () => {}
  onPlayState: (playing: boolean) => void = () => {}
  private views: View[] = []
  private readings: RunEvent[] = []
  private tween: gsap.core.Tween | undefined
  private wasEnded = false

  constructor(public replays: Replay[], private readonly reduced: MediaQueryList) {
    this.current = replays[0]
  }

  /** Swap the runs on offer and keep the same defect selected when the new set has it. */
  load(replays: Replay[], byUser = false) {
    this.pause()
    const wanted = this.current.run.case
    this.replays = replays
    for (const view of this.views) view.load?.(replays)
    this.activate(replays.find((replay) => replay.run.case === wanted) ?? replays[0], byUser)
  }

  add(view: View) {
    this.views.push(view)
  }

  get playing(): boolean {
    return this.tween !== undefined
  }

  get position(): number {
    return positionAtTime(this.end, this.time)
  }

  activate(replay: Replay, byUser = false) {
    this.pause()
    this.current = replay
    this.end = stopTime(replay.run)
    this.readings = samples(replay.run)
    // With reduced motion the run opens on its recorded end, so the screen shows the
    // result rather than a frozen start. The controls still step back through it.
    const still = this.reduced.matches
    this.wasEnded = still
    for (const view of this.views) view.activate?.(replay, byUser)
    this.render(still ? this.end : 0n, { animate: false, source: 'reset' })
  }

  render(at: bigint, options: Partial<RenderOptions> = {}) {
    this.time = at < 0n ? 0n : at > this.end ? this.end : at
    const state = stackState(this.current.run, this.time)
    const ended = this.time === this.end
    const frame: Frame = {
      replay: this.current,
      time: this.time,
      end: this.end,
      position: this.position,
      ended,
      fallen: state.fallen,
      weeks: state.count,
      sample: lastAt(this.readings, this.time),
    }
    const source = options.source ?? 'seek'
    const animate = (options.animate ?? true) && !this.reduced.matches
    const announce = (options.announce ?? false) || (ended && !this.wasEnded)
    this.wasEnded = ended
    for (const view of this.views) view.render(frame, { animate, announce, source })
    this.onMove(source)
  }

  /**
   * Draw the current moment again without motion, for example after a layout change.
   * A redraw is not a seek: the bench record arrives after load, and a seek there pulled
   * the page down into the clock whenever the clock was already half in view.
   */
  refresh() {
    this.render(this.time, { animate: false, source: 'reset' })
  }

  pause() {
    if (!this.tween) return
    this.tween.kill()
    this.tween = undefined
    this.onPlayState(false)
  }

  seek(at: bigint, announce = true) {
    this.pause()
    this.render(at, { announce, source: 'seek' })
  }

  step(weeks: number) {
    this.seek(this.time + BigInt(weeks) * weekNs)
  }

  /** Run the playhead to the end on a clock. With reduced motion, show the end at once. */
  play(fromStart = false, source: Source = 'play') {
    this.pause()
    if (this.reduced.matches) {
      this.render(this.end, { animate: false, announce: true, source: 'seek' })
      return
    }
    if (fromStart || this.time >= this.end) this.render(0n, { animate: false, source })
    const cursor = { position: this.position }
    this.tween = gsap.to(cursor, {
      position: rangeMax,
      duration: Math.max(.5, playSeconds * (1 - cursor.position / rangeMax)),
      ease: 'none',
      onUpdate: () => this.render(timeAtPosition(this.end, cursor.position), { source }),
      onComplete: () => {
        this.tween = undefined
        this.onPlayState(false)
      },
    })
    this.onPlayState(true)
  }

  toggle() {
    if (this.playing) this.pause()
    else this.play()
  }
}
