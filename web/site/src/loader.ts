import { byId } from './shared'

export interface Shutter {
  /** The evidence files finished downloading. */
  transferred(success: boolean): void
  /** The hashes are checked and the page is ready. */
  done(success: boolean): Promise<void>
}

const weights = { fonts: 20, logs: 50, hashes: 30 }
type Step = keyof typeof weights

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
  const opened = performance.now()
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
      shutter.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 400, fill: 'forwards' }) :
      // A heavy door: it jerks up, sticks and drops back twice, then clears.
      shutter.animate([
        { transform: 'translateY(0)', easing: 'cubic-bezier(.3, 0, .6, 1)' },
        { transform: 'translateY(-25%)', offset: .21 },
        { transform: 'translateY(-21%)', offset: .28 },
        { transform: 'translateY(-23%)', offset: .33, easing: 'cubic-bezier(.3, 0, .6, 1)' },
        { transform: 'translateY(-81%)', offset: .72 },
        { transform: 'translateY(-77%)', offset: .78 },
        { transform: 'translateY(-79%)', offset: .83, easing: 'ease-in' },
        { transform: 'translateY(-104%)' },
      ], { duration: 1250, fill: 'forwards' })
    lift.finished.finally(open).catch(() => {})
  }

  const failsafe = window.setTimeout(dismiss, 6000)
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
      // Hold long enough to read the last step, then lift.
      window.setTimeout(dismiss, Math.max(350, 900 - (performance.now() - opened)))
    },
  }
}
