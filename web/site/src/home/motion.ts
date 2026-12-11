import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'
import { motionPath, rangeMax, timeAtPosition } from '../replay-model'
import { byId } from '../shared'
import type { Player } from './player'

/**
 * Chooses how the clock moves. Roomy screens pin the scene and let scroll move
 * the playhead. Small screens use Play and the controls. Reduced motion steps.
 */
export function setupMotion(player: Player, reduced: MediaQueryList, roomy: MediaQueryList, onArrive: (id: string) => void) {
  gsap.registerPlugin(ScrollTrigger)
  let lenis: Lenis | undefined
  let pin: ScrollTrigger | undefined
  let cleanup = () => {}
  const scene = byId('clock-pin')

  // Inside the pin the scroll position follows Play and the controls, so scroll and playhead never disagree.
  player.onMove = (source) => {
    if (source === 'scroll' || !pin || !lenis) return
    if (!pin.isActive) {
      // The clock's own controls pull a half-visible scene into the pin. Other sections never move the page.
      if (source !== 'play' && source !== 'seek') return
      const box = scene.getBoundingClientRect()
      if (box.bottom <= 0 || box.top >= innerHeight) return
    }
    const target = pin.start + (pin.end - pin.start) * player.position / rangeMax
    if (Math.abs(target - lenis.actualScroll) >= 1) lenis.scrollTo(target, { immediate: true, force: true })
  }
  const interrupt = () => {
    if (player.playing && pin?.isActive) player.pause()
  }
  window.addEventListener('wheel', interrupt, { passive: true })
  window.addEventListener('touchmove', interrupt, { passive: true })

  function apply() {
    cleanup()
    cleanup = () => {}
    player.pause()
    const path = motionPath(reduced.matches, roomy.matches)
    document.documentElement.dataset.motion = path
    player.refresh()
    if (path !== 'pinned') return

    let progress = -1
    const smooth = new Lenis({ autoRaf: false, lerp: .1, anchors: false })
    lenis = smooth
    const frame = (seconds: number) => smooth.raf(seconds * 1000)
    gsap.ticker.add(frame)
    gsap.ticker.lagSmoothing(500, 33)
    smooth.on('scroll', ScrollTrigger.update)
    const trigger = ScrollTrigger.create({
      trigger: byId('run'),
      pin: scene,
      start: 'top top',
      end: '+=160%',
      anticipatePin: 1,
      onUpdate(self) {
        // Scroll outside the pin leaves the progress unchanged. It must not move the playhead.
        if (self.progress === progress) return
        progress = self.progress
        const target = self.progress * rangeMax
        const pixel = rangeMax / Math.max(1, self.end - self.start)
        // Ignore the scroll moves this module made to follow the playhead.
        if (Math.abs(target - player.position) <= pixel * 1.5) return
        player.pause()
        player.render(timeAtPosition(player.end, target), { source: 'scroll' })
      },
    })
    pin = trigger
    cleanup = () => {
      trigger.kill()
      smooth.destroy()
      gsap.ticker.remove(frame)
      lenis = undefined
      pin = undefined
    }
  }

  for (const query of [roomy, reduced]) query.addEventListener('change', apply)
  apply()
  void document.fonts.ready.then(() => ScrollTrigger.refresh())

  function go(id: string, smoothly: boolean) {
    const target = document.getElementById(id)
    if (!target) return
    target.querySelector<HTMLElement>('h2[tabindex]')?.focus({ preventScroll: true })
    if (lenis) {
      // Measured from the real scroll position, so a jump made by keyboard focus cannot skew it.
      const top = target.getBoundingClientRect().top + window.scrollY
      lenis.scrollTo(top, { immediate: !smoothly, onComplete: () => onArrive(id) })
    }
    if (!lenis) {
      target.scrollIntoView({ behavior: smoothly && !reduced.matches ? 'smooth' : 'auto' })
      onArrive(id)
    }
  }
  for (const link of document.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')) {
    const id = link.getAttribute('href')?.slice(1)
    if (!id || id === 'main') continue
    link.addEventListener('click', (event) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
      event.preventDefault()
      if (location.hash !== `#${id}`) history.pushState(null, '', `#${id}`)
      go(id, true)
    })
  }
  if (location.hash.length > 1) go(location.hash.slice(1), false)
}
