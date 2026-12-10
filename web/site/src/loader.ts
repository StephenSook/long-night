import { byId } from './shared'

export function nightShutter() {
  const shutter = byId('shutter')
  const status = byId('boot-status')
  const fill = byId('boot-fill')
  const root = document.documentElement
  let progress = 0
  let finished = false
  let unavailable = false
  const opened = performance.now()
  const complete = (weight: number, loaded: boolean) => {
    if (finished) return
    unavailable ||= !loaded
    if (loaded) progress += weight
    fill.style.width = `${progress}%`
    status.textContent = `${progress}% loaded.${unavailable ? ' Some assets are unavailable.' : ''}`
  }
  const failsafe = window.setTimeout(() => dismiss(), 6000)

  function dismiss() {
    if (finished) return
    finished = true
    window.clearTimeout(failsafe)
    if (!root.classList.contains('booting')) return
    if (shutter.contains(document.activeElement)) {
      root.classList.remove('booting')
      byId('main').focus({ preventScroll: true })
      return
    }
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      shutter.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 400, fill: 'forwards' })
        .finished.finally(() => root.classList.remove('booting')).catch(() => {})
      return
    }
    shutter.animate([
      { transform: 'translateY(0)', easing: 'cubic-bezier(.3,0,.6,1)' },
      { transform: 'translateY(-24%)', offset: .22 },
      { transform: 'translateY(-20%)', offset: .29 },
      { transform: 'translateY(-82%)', offset: .76 },
      { transform: 'translateY(-77%)', offset: .83 },
      { transform: 'translateY(-105%)' },
    ], { duration: 1250, fill: 'forwards' }).finished
      .finally(() => root.classList.remove('booting')).catch(() => {})
  }

  byId('skip-loader').addEventListener('click', () => {
    finished = true
    window.clearTimeout(failsafe)
  })
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && root.classList.contains('booting')) byId('skip-loader').click()
  })
  const fonts = Promise.all([
    document.fonts.load('800 2rem "Bricolage Grotesque"'),
    document.fonts.load('400 1rem "Inter Variable"'),
    document.fonts.load('400 1rem "IBM Plex Mono"'),
  ]).then(
    (faces) => complete(20, faces.every((group) => group.length > 0)),
    () => complete(20, false),
  )
  return {
    transferred: (success: boolean) => complete(50, success),
    async done(success: boolean) {
      complete(30, success)
      await fonts
      if (!finished) window.setTimeout(dismiss, Math.max(0, 300 - (performance.now() - opened)))
    },
  }
}
