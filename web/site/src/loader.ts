import { byId } from './shared'

export interface Shutter {
  /** The evidence files finished downloading. */
  transferred(success: boolean): void
  /** The hashes are checked and the page is ready. */
  done(success: boolean): Promise<void>
}

const weights = { fonts: 20, logs: 50, hashes: 30 }
type Step = keyof typeof weights
/** The shutter starts to lift no later than this after it opened, ready or not. */
const capMs = 550
/** How long the lift takes. With capMs the hero is clear by about 1 s. */
const liftMs = 450

function loadFonts(): Promise<boolean> {
  return Promise.all([
    document.fonts.load('800 condensed 2rem "Bricolage Grotesque Variable"'),
    document.fonts.load('400 1rem "Inter Variable"'),
    document.fonts.load('600 1rem "IBM Plex Mono"'),
  ]).then((faces) => faces.every((group) => group.length > 0), () => false)
}

/**
 * The night shutter. Progress counts real work only: fonts, log downloads
 * and hash checks. Two failsafes and a Skip button mean it never blocks.
 */
export function nightShutter(): Shutter {
  const root = document.documentElement
  const fonts = loadFonts()
  if (!root.classList.contains('booting')) {
    return { transferred() {}, async done() {} }
  }

  const shutter = byId('shutter')
  const status = byId('boot-status')
  const fill = byId('boot-fill')
  let progress = 0
  let finished = false
  let unavailable = false

  function complete(step: Step, loaded: boolean) {
    if (finished) return
    unavailable ||= !loaded
    if (loaded) progress += weights[step]
    byId(`boot-${step}`).dataset.state = loaded ? 'done' : 'failed'
    fill.style.width = `${progress}%`
    status.textContent = `Opening. ${progress}% loaded.${unavailable ? ' Some files are unavailable.' : ''}`
  }

  function remember() {
    try {
      sessionStorage.setItem('ln-shutter', '1')
    } catch {
      // Private browsing can refuse storage. The shutter then shows again.
    }
  }

  function open() {
    root.classList.remove('booting')
    root.classList.add('entered')
  }

  function dismiss() {
    if (finished) return
    finished = true
    window.clearTimeout(failsafe)
    remember()
    if (!root.classList.contains('booting')) return
    if (shutter.contains(document.activeElement)) {
      open()
      byId('main').focus({ preventScroll: true })
      return
    }
    root.classList.add('entered')
    const lift = matchMedia('(prefers-reduced-motion: reduce)').matches ?
      shutter.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: 'forwards' }) :
      // A heavy door: it jerks up, sticks once, then clears.
      shutter.animate([
        { transform: 'translateY(0)', easing: 'cubic-bezier(.3, 0, .6, 1)' },
        { transform: 'translateY(-24%)', offset: .3 },
        { transform: 'translateY(-20%)', offset: .42, easing: 'cubic-bezier(.5, 0, .9, .6)' },
        { transform: 'translateY(-104%)' },
      ], { duration: liftMs, fill: 'forwards' })
    lift.finished.finally(open).catch(() => {})
  }

  // The cap: the page underneath already shows its own loading states, so the shutter never waits longer.
  const failsafe = window.setTimeout(dismiss, capMs)
  byId('skip-loader').addEventListener('click', () => {
    finished = true
    window.clearTimeout(failsafe)
    remember()
  })
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && root.classList.contains('booting')) byId('skip-loader').click()
  })
  void fonts.then((loaded) => complete('fonts', loaded))

  return {
    transferred: (success) => complete('logs', success),
    async done(success) {
      complete('hashes', success)
      await fonts
      if (finished) return
      if (!unavailable) status.textContent = 'Ready. 100% loaded.'
      // Lift as soon as the page is ready. First paint is a few hundred ms, so there is nothing to wait for.
      dismiss()
    },
  }
}
