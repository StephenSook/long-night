import { mkdirSync } from 'node:fs'
import { createServer, type ServerResponse } from 'node:http'
import type { AddressInfo } from 'node:net'
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

// Outside Playwright's own output folder, which it empties at the start of every run.
const shots = 'e2e-shots'
mkdirSync(shots, { recursive: true })

/** A picture for a person to look at. CSS pixels, so a long phone page stays inside the size a browser can capture. */
async function shot(page: Page, project: string, name: string, fullPage = true) {
  await page.screenshot({ path: `${shots}/${project}-${name}.png`, fullPage, scale: 'css' })
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).analyze()
  expect(results.violations.map((violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(' ')).join(' | ')}`)).toEqual([])
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow).toBeLessThanOrEqual(0)
}

/** Fails the test on any console error or failed request the page makes. */
function watch(page: Page) {
  const problems: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') problems.push(`console: ${message.text()}`)
  })
  page.on('pageerror', (error) => problems.push(`page error: ${error.message}`))
  page.on('requestfailed', (request) => problems.push(`request failed: ${request.url()}`))
  return problems
}

async function openHome(page: Page) {
  await page.goto('/?shutter=off')
  await expect(page.locator('#clock')).toBeVisible()
  await expect(page.locator('#clock-source')).toHaveText('REPLAY · QNX GUEST LOG')
}

test.describe('Home', () => {
  test('replays a QNX guest log by default, to the failure day, with the twins', async ({ page }, info) => {
    const problems = watch(page)
    await openHome(page)
    await expect(page.locator('h1')).toHaveText('See the day it breaks.')
    await expectNoSidewaysScroll(page)
    // Let the hero finish fading in before the picture.
    await page.waitForTimeout(1400)
    await expectNoSidewaysScroll(page)
    await shot(page, info.project.name, 'home-top', false)

    // The bench record loads after the guest logs. Wait for it, so the twins can be drawn.
    await expect(page.locator('#twins-note')).toHaveAttribute('data-state', 'shown')
    await page.locator('#jump').click()
    await expect(page.locator('#day')).toHaveText('170.67')
    await expect(page.locator('#state-word')).toHaveText('Failure detected')
    await expect(page.locator('#twin-rt-chip')).toHaveText('● ALIVE')
    // The fault first: STOPPED with no stamp. Then SLM's restart: the stamp, and the aged copy ALIVE again.
    await expect(page.locator('#twin-aged-chip')).toHaveText('× STOPPED')
    await expect(page.locator('#twin-stamp')).not.toHaveClass(/show/)
    await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
    await expect(page.locator('#twin-aged-chip')).toHaveText('● ALIVE')
    // Two recordings share the screen, and the note says so.
    await expect(page.locator('#twins-facts')).toHaveText('The day and the slots replay a counted run. ' +
      'The two lines replay a separate bench with the same event hash. Aged PID 11059230 to 11280414, restarts 1. ' +
      'Real-time PID 10948629, restarts 0. Line shapes are illustrative.')
    await expect(page.locator('.last-failed .milestone-check')).toHaveText('× Failed here')
    await page.locator('#machine').scrollIntoViewIfNeeded()
    await page.waitForTimeout(1300)
    await page.locator('#machine').screenshot({ path: `${shots}/${info.project.name}-home-machine-failed.png` })
    await shot(page, info.project.name, 'home-clock-failed', false)

    const receipt = page.locator('#receipt-card')
    await expect(receipt).toContainText('table-1-20261211T053400Z')
    await expect(receipt).toContainText('170.666667')
    await expect(receipt).toContainText('b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb')
    await expect(receipt).toContainText('Rebuilt log matches the SHA-256 on its receipt')
    await expect(receipt).toContainText('Same event hash on 5 of 5 guest runs and on the host model')
    expect(problems).toEqual([])
  })

  test('reads the guest wrap day everywhere the guest is the source, and labels the model when shown', async ({ page }) => {
    await openHome(page)
    await page.locator('.defect-card[data-case="wrap"]').click()
    const receipt = page.locator('#receipt-card')
    await expect(receipt).toContainText('248.551389')
    await expect(receipt).toContainText('Same event hash on 5 of 5 guest runs')
    await expect(receipt).not.toContainText('host model')
    // The twin bench ran the alarm-table defect only: no twin lines for the counter.
    await expect(page.locator('#twins')).toBeHidden()
    await expect(page.locator('#twins-facts')).toContainText('recorded with the alarm-table defect')

    await expect(page.locator('.defect-card[data-case="wrap"] .defect-day')).toHaveText('Breaks on day 248.551389')
    await page.locator('#source-toggle').click()
    await expect(page.locator('#clock-source')).toHaveText('REPLAY · REFERENCE MODEL, not a QNX run')
    await expect(page.locator('.defect-card[data-case="wrap"] .defect-day')).toHaveText('Breaks on day 248.551348')
    // The host model reaches the alarm-table day too, and still gets no QNX bench states.
    await page.locator('.defect-card[data-case="table"]').click()
    await page.locator('#jump').click()
    await expect(page.locator('#day')).toHaveText('170.67')
    await expect(page.locator('#twins')).toBeHidden()
    await expect(page.locator('#twins-facts')).toHaveText('The twin lines belong to the QNX guest log. Switch back to see both copies.')
    await expect(page.locator('#clock-status')).not.toContainText('SLM restarted it')
    await page.locator('.defect-card[data-case="wrap"]').click()
    await expect(receipt).toContainText('248.551348')
    await expect(receipt).toContainText('REFERENCE MODEL, not a QNX run')
    await expect(receipt).not.toContainText('248.551389')
    await page.locator('#source-toggle').click()
    await expect(page.locator('#clock-source')).toHaveText('REPLAY · QNX GUEST LOG')
    await expect(receipt).toContainText('248.551389')
  })

  test('stays at the top of the page when the bench record arrives after load', async ({ page }) => {
    await openHome(page)
    await expect(page.locator('#twins-note')).toHaveAttribute('data-state', 'shown')
    await page.waitForTimeout(500)
    expect(await page.evaluate(() => scrollY)).toBe(0)
  })

  test('keeps Play on the pinned screen at common laptop heights', async ({ page }) => {
    test.skip((page.viewportSize()?.width ?? 0) < 821, 'the clock is pinned on a desk only')
    for (const size of [{ width: 1280, height: 720 }, { width: 1366, height: 768 }, { width: 1440, height: 789 }, { width: 1536, height: 730 }]) {
      await page.setViewportSize(size)
      await openHome(page)
      await expect(page.locator('#twins-note')).toHaveAttribute('data-state', 'shown')
      expect(await page.evaluate(() => document.documentElement.dataset.motion)).toBe('pinned')
      // Just inside the pin, where "Watch the replay" lands.
      await page.evaluate(() => {
        const scene = document.getElementById('run')
        if (scene) scrollTo(0, scene.getBoundingClientRect().top + scrollY + 2)
      })
      // The whole button, not only its top edge, is on screen.
      const play = await page.locator('#play').boundingBox()
      expect(play?.y ?? -1).toBeGreaterThanOrEqual(0)
      expect((play?.y ?? size.height) + (play?.height ?? 1)).toBeLessThanOrEqual(size.height)
    }
  })

  test('drops the bench restart line and the twin lines when the host model takes over', async ({ page }) => {
    await openHome(page)
    // The bench record loads after the guest logs. Wait for it, so the twins can be drawn.
    await expect(page.locator('#twins-note')).toHaveAttribute('data-state', 'shown')
    await page.locator('#jump').click()
    await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
    await expect(page.locator('#clock-status')).toContainText('In the recorded bench, SLM restarted it')
    await page.locator('#source-toggle').click()
    await expect(page.locator('#clock-source')).toHaveText('REPLAY · REFERENCE MODEL, not a QNX run')
    await expect(page.locator('#twins')).toBeHidden()
    await expect(page.locator('#clock-status')).not.toContainText('SLM restarted it')
    await page.locator('#jump').click()
    await expect(page.locator('#day')).toHaveText('170.67')
    await expect(page.locator('#twins')).toBeHidden()
    await expect(page.locator('#clock-status')).not.toContainText('SLM restarted it')
    await page.locator('#source-toggle').click()
    await page.locator('#jump').click()
    await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
  })

  test('has no accessibility violations at the start or on the failure day', async ({ page }) => {
    await openHome(page)
    // The hero fades in. Contrast is judged on the settled page.
    await page.waitForTimeout(1500)
    await expect(page.locator('#twin-aged-chip')).toHaveText('● ALIVE')
    await expectAccessible(page)
    await page.locator('#jump').click()
    await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
    await page.waitForTimeout(1300)
    await expectAccessible(page)
  })

  test('draws the diagram that fits the screen, and every section', async ({ page }, info) => {
    await openHome(page)
    const wide = (page.viewportSize()?.width ?? 0) > 760
    await expect(page.locator('.how-wide')).toBeVisible({ visible: wide })
    await expect(page.locator('.how-tall')).toBeVisible({ visible: !wide })
    for (const id of ['defects', 'stack', 'receipt', 'how']) {
      await page.locator(`#${id}`).scrollIntoViewIfNeeded()
      await page.waitForTimeout(id === 'receipt' ? 1300 : 500)
      await page.locator(`#${id}`).screenshot({ path: `${shots}/${info.project.name}-home-${id}.png` })
    }
    await expect(page.locator('.slot').first()).toBeVisible()
    await expectNoSidewaysScroll(page)
  })
})

test.describe('Home with reduced motion', () => {
  test.use({ reducedMotion: 'reduce' })
  test('opens on the final reading with the twins already told', async ({ page }, info) => {
    // Record every state the aged chip shows, so the order can be checked after the page settles.
    await page.addInitScript(() => {
      const seen: string[] = []
      Object.assign(window, { agedChipStates: seen })
      new MutationObserver(() => {
        const chip = document.getElementById('twin-aged-chip')
        const stamp = document.getElementById('twin-stamp')?.classList.contains('show') ? ' + stamp' : ''
        const entry = `${chip?.textContent ?? ''}${stamp}`
        if (chip && seen.at(-1) !== entry) seen.push(entry)
      }).observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] })
    })
    await openHome(page)
    await expect(page.locator('#day')).toHaveText('170.67')
    await expect(page.locator('#twin-aged-chip')).toHaveText('● ALIVE')
    await expect(page.locator('#twin-stamp')).toBeVisible()
    const states = await page.evaluate(() => (window as unknown as { agedChipStates: string[] }).agedChipStates)
    // STOPPED with no stamp comes first, then ALIVE beside the restart stamp, and nothing after it.
    expect(states).toContain('× STOPPED')
    expect(states.at(-1)).toBe('● ALIVE + stamp')
    expect(states.indexOf('× STOPPED')).toBeLessThan(states.lastIndexOf('● ALIVE + stamp'))
    expect(states).not.toContain('× STOPPED + stamp')
    expect(await page.evaluate(() => document.documentElement.dataset.motion)).toBe('static')
    await page.locator('#machine').scrollIntoViewIfNeeded()
    await shot(page, info.project.name, 'home-reduced-motion', false)
    await expectAccessible(page)
  })
})

test.describe('Evidence', () => {
  test('rebuilds and checks 15 guest logs, and says how the host model compares', async ({ page }, info) => {
    const problems = watch(page)
    await page.goto('/evidence')
    await expect(page.locator('#evidence-status')).toHaveText('15 QNX guest logs rebuilt and checked in this browser: 15 PASS, 0 FAIL.', { timeout: 30_000 })
    await expect(page.locator('#evidence-list .verdict.pass')).toHaveCount(3)
    await expect(page.locator('.run-row')).toHaveCount(15)
    await expect(page.locator('#model-table')).toHaveText('✓ The host model log holds this same event hash')
    await expect(page.locator('#model-wrap')).toContainText('No shared hash.')
    await expect(page.locator('#model-wrap')).toContainText('day 248.551389')
    await expect(page.locator('#case-wrap')).toContainText('Failure at day 248.551389')
    await expect(page.locator('#case-table')).toContainText('One event hash on 5 of 5 runs')
    await expect(page.locator('#model-status')).toHaveText('2 model logs checked in this browser: 2 PASS, 0 FAIL.')
    await expect(page.locator('#qnx code', { hasText: 'on -R' })).toHaveCount(1)
    await expectNoSidewaysScroll(page)
    await shot(page, info.project.name, 'evidence')
    await expectAccessible(page)

    for (const fold of await page.locator('details').all()) await fold.evaluate((node: HTMLDetailsElement) => { node.open = true })
    await expect(page.locator('#model-list .evidence-card')).toHaveCount(2)
    await expect(page.locator('#model-list')).toContainText('248.551348')
    await expectNoSidewaysScroll(page)
    await shot(page, info.project.name, 'evidence-open')
    await expectAccessible(page)
    expect(problems).toEqual([])
  })

  test('lands on the run a receipt links to', async ({ page }) => {
    await page.goto('/evidence#log-wrap-1-20261211T053616Z')
    const row = page.locator('#log-wrap-1-20261211T053616Z')
    await expect(row).toBeInViewport({ timeout: 30_000 })
    await expect(row).toContainText('✓ PASS')
  })
})

test.describe('Twin panel', () => {
  test('puts the twins on the first screen, with the steps in one row under them', async ({ page }) => {
    await page.goto('/panel?source=replay')
    await expect(page.locator('.panel-step')).toHaveCount(8)
    const box = async (selector: string) => {
      const found = await page.locator(selector).boundingBox()
      if (!found) throw new Error(`${selector} has no box`)
      return found
    }
    const height = page.viewportSize()?.height ?? 0
    const rt = await box('#rt-twin')
    const aged = await box('#aged-twin')
    // Both cards start on the first screen: side by side on a desk, one above the other on a phone.
    expect(rt.y).toBeLessThan(height * .4)
    expect(aged.y).toBeLessThan(height * .7)
    const steps = page.locator('.panel-step')
    const first = await box('.panel-step >> nth=0')
    const last = await box('.panel-step >> nth=7')
    expect(first.y).toBeGreaterThan(Math.max(rt.y + rt.height, aged.y + aged.height))
    // One row: the last step sits level with the first.
    expect(Math.abs(last.y - first.y)).toBeLessThan(2)
    await expect(steps.nth(0)).toHaveAttribute('aria-current', 'step')
    await expect(page.locator('#step-caption')).toContainText('1. Both copies alive.')
  })

  test('replays the recorded F-key bench by default: the press, the fault, the fixed build and its horizon', async ({ page }, info) => {
    const problems = watch(page)
    const local: string[] = []
    page.on('request', (request) => {
      if (/:8091\b/.test(request.url())) local.push(request.url())
    })
    await page.goto('/panel?source=replay')
    await expect(page.locator('#stream-state')).toHaveText('REPLAY')
    await expect(page.locator('#stream-note')).toContainText('Replay of a recorded run on the QNX 8.0 guest in QEMU.')
    await expect(page.locator('#stream-note')).toContainText('Breath shapes are illustrative.')
    // The file path and the binary hashes sit in the record under the twins, not on the working cards.
    await expect(page.locator('#replay-file')).toBeHidden()
    await expect(page.locator('#rt-exe-row')).toBeHidden()
    await expect(page.locator('#aged-exe-row')).toBeHidden()
    await expect(page.locator('#ledger-facts')).toContainText('REPLAY / QNX GUEST / evidence/fkey-panel/twin-fkey-panel-20261212T030730Z/frames.jsonl')
    await expect(page.locator('#ledger-facts')).toContainText('Both copies: SHA-256 prefix 874e24e4a154.')
    await expect(page.locator('#ledger-facts')).toContainText('SHA-256 prefix 874e24e4a154, then bef66bcd220d: a different build.')
    await expect(page.locator('.panel-step')).toHaveCount(8)
    await expect(page.locator('#rt-pid')).toHaveText('10948629')
    await expect(page.locator('#aged-pid')).toHaveText('11059230')
    await expect(page.locator('#aged-build')).toHaveText('ventd, with the planted fault')
    // A replay never builds the live F control.
    await expect(page.locator('#fkey-block')).toHaveCount(0)
    await shot(page, info.project.name, 'panel-start')

    await page.locator('.panel-step').nth(1).click()
    await expect(page.locator('#fault-wait')).toHaveText(
      "F pressed in the live panel. Requested at virtual day 25.534722. The aged copy's next start runs the fixed build.")
    await expect(page.locator('#aged-state')).toHaveText('ALIVE')
    await shot(page, info.project.name, 'panel-press')

    await page.locator('.panel-step').nth(3).click()
    await expect(page.locator('#aged-state')).toHaveText('STOPPED')
    await expect(page.locator('#rt-state')).toHaveText('ALIVE')
    await expect(page.locator('#fault-day')).toHaveText('170.666667')
    await expect(page.locator('#fault-hash-label')).toHaveText('Event SHA-256')
    await expect(page.locator('#fault-hash')).toHaveText('b7fa115f14a21f4d1e9f37e0faf34802dbd7a0b5318f150ef624bad4c4d11ddb')
    await expect(page.locator('#panel-fault')).not.toContainText('Forecast interval')
    await expect(page.locator('#fault-press')).toHaveText('Virtual day 25.534722, before this fault')
    await shot(page, info.project.name, 'panel-stopped')

    await page.locator('.panel-step').nth(4).click()
    await expect(page.locator('#aged-state')).toHaveText('ALIVE')
    await expect(page.locator('#aged-pid')).toHaveText('11280414')
    await expect(page.locator('#aged-restarts')).toHaveText('1')
    await expect(page.locator('#aged-exe-row')).toBeHidden()
    await expect(page.locator('#aged-build')).toHaveText('ventd-fixed, the fixed build')
    await expect(page.locator('.panel-step[aria-current="step"]')).toContainText('SHA-256 prefix bef66bcd220d, was 874e24e4a154.')
    await expect(page.locator('#rt-pid')).toHaveText('10948629')
    await expect(page.locator('#rt-restarts')).toHaveText('0')
    await expect(page.locator('#panel-horizon')).toBeHidden()
    await shot(page, info.project.name, 'panel-restarted')

    await page.locator('.panel-step').nth(5).click()
    await expect(page.locator('#panel-watchdog')).toHaveText('Watchdog DOWN')
    await page.locator('.panel-step').nth(6).click()
    await expect(page.locator('#panel-watchdog')).toHaveText('Watchdog UP')

    // The last frame says STOPPED. The run's own log says it reached its horizon, so the end reads as a success.
    await page.locator('.panel-step').nth(7).click()
    await expect(page.locator('.panel-step[aria-current="step"]')).toContainText('Fixed build reached virtual day 3,652')
    await expect(page.locator('#aged-state')).toHaveText('ENDED')
    await expect(page.locator('#aged-empty')).toHaveText('Reached virtual day 3,652')
    await expect(page.locator('#rt-state')).toHaveText('ALIVE')
    await expect(page.locator('#panel-horizon')).toBeVisible()
    await expect(page.locator('#horizon-title')).toHaveText('ventd-fixed reached virtual day 3,652')
    await expect(page.locator('#horizon-outcome')).toHaveText('NO_FAILURE, 7,305 events')
    await expect(page.locator('#horizon-exit')).toHaveText('0')
    await expect(page.locator('#horizon-exe')).toHaveText('bef66bcd220d')
    await expect(page.locator('#horizon-hash')).toHaveText('357f1adaebf26de8c14e5acaa889ba03ce96ec3f60ad527c10cf36e85c51e613')
    await expect(page.locator('#ledger-facts')).toContainText('PID 11059230, then PID 11280414 after the fault. Restarts 0, then 1.')
    await expect(page.locator('#ledger-facts')).toContainText('39 of 39 passed')
    await expect(page.locator('#ledger-facts')).toContainText('A test browser pressed F in the live panel.')
    await expect(page.locator('#guest-date-block')).toHaveCount(0)
    await expectNoSidewaysScroll(page)
    await shot(page, info.project.name, 'panel-horizon')
    await expectAccessible(page)

    // Going back a step takes the success card away again.
    await page.locator('.panel-step').nth(4).click()
    await expect(page.locator('#panel-horizon')).toBeHidden()
    await expect(page.locator('#aged-state')).toHaveText('ALIVE')

    await page.locator('#bench-picker button', { hasText: 'Twin bench with the watchdog test' }).click()
    await expect(page.locator('#ledger-facts')).toContainText('evidence/bench/bench-20261211T065311Z/frames.jsonl')
    await expect(page.locator('.panel-step')).toHaveCount(6)
    await expect(page.locator('#rt-pid')).toHaveText('22147102')
    await expect(page.locator('#lede-replay')).toBeHidden()
    await page.locator('.panel-step').nth(2).click()
    await expect(page.locator('#fault-hash')).toHaveText('None sent in this recorded bench')
    await expect(page.locator('#fault-press-row')).toBeHidden()
    await expect(page.locator('#aged-build-row')).toBeHidden()
    await page.locator('.panel-step').nth(5).click()
    await expect(page.locator('#panel-horizon')).toBeHidden()
    await expect(page.locator('#ledger-facts')).toContainText('25 of 25 passed')

    await page.locator('#bench-picker button', { hasText: 'Twin bench with process lists' }).click()
    await expect(page.locator('#ledger-facts')).toContainText('evidence/film/ln-t1-20261211T073206Z/frames.jsonl')
    await expect(page.locator('#rt-pid')).toHaveText('6094878')
    expect(local).toEqual([])
    expect(problems).toEqual([])
  })

  test('does not credit a browser without its answer record', async ({ page }) => {
    await page.route('**/bench/index.json', async (route) => {
      const data = await (await route.fetch()).json()
      delete data.benches[0].fkey.panel_source
      data.benches[0].fkey.answer = null
      await route.fulfill({ json: data })
    })
    await page.goto('/panel?source=replay')
    await page.locator('.panel-step').nth(1).click()
    await expect(page.locator('#fault-wait')).toContainText('warpd recorded the request')
    await expect(page.locator('#ledger-facts')).not.toContainText('browser pressed')
    await expect(page.locator('#lede-replay')).toBeHidden()
  })

  test('plays the steps by itself, and falls back to the bench when no bridge answers', async ({ page }) => {
    const tried: string[] = []
    await page.route(/:8091\//, (route) => {
      tried.push(route.request().url())
      return route.abort('connectionrefused')
    })
    await page.goto('/panel')
    // Served from this machine, the panel tries the bridge first. Nothing answers, so the bench plays.
    await expect(page.locator('#stream-state')).toHaveText('REPLAY', { timeout: 10_000 })
    await expect(page.locator('.panel-step[aria-current="step"]')).toContainText('ventd-aged is back on the fixed build', { timeout: 20_000 })
    await expect(page.locator('#aged-pid')).toHaveText('11280414')
    // The bridge was really tried first, at the default address and nowhere else.
    expect(tried).toEqual(['http://127.0.0.1:8091/events'])
  })
})

test('keeps the Setup form on the screen and refuses a public address', async ({ page }) => {
  await page.goto('/panel?source=replay')
  await page.locator('#panel-setup summary').click()
  const form = page.locator('#bridge-form')
  await expect(form).toBeVisible()
  const box = await form.boundingBox()
  const width = page.viewportSize()?.width ?? 0
  expect(box && box.x >= 0 && box.x + box.width <= width).toBe(true)
  await page.locator('#bridge-address').fill('https://example.org')
  await page.locator('#bridge-form button').click()
  await expect(page.locator('#setup-error')).toHaveText('Use an HTTP or HTTPS loopback or private IP address.')
  await expect(page.locator('#stream-state')).toHaveText('REPLAY')
})

test('connects to a live bridge from Setup, shows its frames, and says when the stream is lost', async ({ page }) => {
  // A stand-in bridge that speaks panel protocol v1, so the live path is tested without a guest.
  const open: ServerResponse[] = []
  const frame = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify({ v: 1, ...data })}\n\n`
  const server = createServer((request, response) => {
    if (request.url !== '/events') {
      response.writeHead(404).end()
      return
    }
    response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': '*' })
    response.write(frame('hello', { boot_id: 'test-bench', guest_uname: 'QNX test stand-in\n' }))
    response.write(frame('twin', { twin: 'rt', state: 'ALIVE', pid: 4101, restarts: 0, exe_sha256: 'abcdefabcdef' }))
    response.write(frame('twin', { twin: 'aged', state: 'ALIVE', pid: 4202, restarts: 0, exe_sha256: 'abcdefabcdef' }))
    response.write(frame('watchdog', { state: 'UP' }))
    open.push(response)
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const beat = setInterval(() => { for (const response of open) response.write(frame('heartbeat', {})) }, 300)
  try {
    const { port } = server.address() as AddressInfo
    await page.goto('/panel?source=replay')
    await page.locator('#panel-setup summary').click()
    await page.locator('#bridge-address').fill(`http://127.0.0.1:${port}`)
    await page.locator('#bridge-form button').click()
    await expect(page.locator('#stream-state')).toHaveText('LIVE')
    await expect(page.locator('.panel-lede')).toBeHidden()
    await expect(page.locator('#aged-restarts')).toHaveText('0')
    await expect(page.locator('#lede-replay')).toBeHidden()
    await expect(page.locator('#rt-pid')).toHaveText('4101')
    await expect(page.locator('#aged-pid')).toHaveText('4202')
    // A live bench has no record under it yet, so each card names the file its copy runs.
    await expect(page.locator('#aged-exe-row')).toBeVisible()
    await expect(page.locator('#panel-watchdog')).toHaveText('Watchdog UP')
    // Live means live: the recorded bench's steps and record are gone.
    await expect(page.locator('.panel-step')).toHaveCount(0)
    await expect(page.locator('#panel-ledger')).toBeHidden()
    await expect(page.locator('#fault-wait')).toBeVisible()

    for (const response of open) {
      response.write(frame('fault', { twin: 'aged', defect: 'table', virtual_day: 170.666667, receipt_sha256: null }))
      response.write(frame('twin', { twin: 'aged', state: 'STOPPED', pid: 4202, restarts: 0, exe_sha256: 'abcdefabcdef' }))
    }
    await expect(page.locator('#fault-day')).toHaveText('170.666667')
    await expect(page.locator('#fault-hash')).toHaveText('Not sent yet. The bridge sends it once warpd closes the run log.')
    await expect(page.locator('#aged-state')).toHaveText('STOPPED')
    await expect(page.locator('#rt-state')).toHaveText('ALIVE')

    clearInterval(beat)
    for (const response of open) response.destroy()
    await expect(page.locator('#stream-state')).toHaveText('STREAM LOST')
    await expect(page.locator('#stream-note')).toHaveText('The bridge went quiet. Showing the last data received.')
    await expect(page.locator('#panel-reconnect')).toBeVisible()
    await page.locator('#panel-replay').click()
    await expect(page.locator('#stream-state')).toHaveText('REPLAY')
    await expect(page.locator('#lede-replay')).toBeVisible()
    await expect(page.locator('#rt-pid')).toHaveText('10948629')
  } finally {
    clearInterval(beat)
    server.closeAllConnections()
    await new Promise((resolve) => server.close(resolve))
  }
})

test.describe('The F key', () => {
  const token = '5f'.repeat(32)
  const frame = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify({ v: 1, ...data })}\n\n`

  /**
   * A stand-in bridge with lnbridge's F-key rules: the preflight is answered only for a
   * page on this machine and names it, and the POST needs the token in its header.
   * With preflight false it answers OPTIONS the way lnbridge did before (400).
   */
  async function standIn(preflight: boolean) {
    const open: ServerResponse[] = []
    const posts: { url: string; token: string | undefined }[] = []
    const server = createServer((request, response) => {
      const origin = request.headers.origin ?? ''
      const local = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin)
      if (request.url === '/swap-fixed' && request.method === 'OPTIONS') {
        if (!preflight || !local) {
          response.writeHead(preflight ? 403 : 400, preflight ? {} : { 'Access-Control-Allow-Origin': '*' }).end()
          return
        }
        response.writeHead(204, { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'POST',
          'Access-Control-Allow-Headers': 'X-Swap-Token', Vary: 'Origin' }).end()
        return
      }
      if (request.url === '/swap-fixed' && request.method === 'POST') {
        const sent = request.headers['x-swap-token']
        posts.push({ url: request.url, token: typeof sent === 'string' ? sent : undefined })
        const json = { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' }
        if (sent !== token) {
          response.writeHead(403, json).end(JSON.stringify({ v: 1, error: 'a missing or wrong swap token' }))
          return
        }
        response.writeHead(200, json).end(JSON.stringify({ v: 1, swap: 'fixed', warpctl_exit: 0,
          message: "warpctl: warpd recorded it at virtual day 6.300000: the aged copy's next start runs the fixed build" }))
        return
      }
      if (request.url !== '/events') {
        response.writeHead(404).end()
        return
      }
      response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': '*' })
      response.write(frame('hello', { boot_id: 'test-bench', guest_uname: 'QNX test stand-in\n' }))
      response.write(frame('twin', { twin: 'rt', state: 'ALIVE', pid: 4101, restarts: 0, exe_sha256: 'aaaaaaaaaaaa' }))
      response.write(frame('twin', { twin: 'aged', state: 'ALIVE', pid: 4202, restarts: 0, exe_sha256: 'aaaaaaaaaaaa' }))
      response.write(frame('watchdog', { state: 'UP' }))
      open.push(response)
    })
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const beat = setInterval(() => { for (const response of open) response.write(frame('heartbeat', {})) }, 300)
    const close = async () => {
      clearInterval(beat)
      server.closeAllConnections()
      await new Promise((resolve) => server.close(resolve))
    }
    return { port: (server.address() as AddressInfo).port, open, posts, close }
  }

  async function goLive(page: Page, port: number) {
    await page.goto('/panel?source=replay')
    await expect(page.locator('#fkey-block')).toHaveCount(0)
    await page.locator('#panel-setup summary').click()
    await page.locator('#bridge-address').fill(`http://127.0.0.1:${port}`)
    await page.locator('#bridge-form button').click()
    await expect(page.locator('#stream-state')).toHaveText('LIVE')
  }

  test('exists only live: a replay shows none and an F press there sends nothing', async ({ page }) => {
    const sent: string[] = []
    page.on('request', (request) => {
      if (request.url().includes('/swap-fixed')) sent.push(request.url())
    })
    await page.goto('/panel?source=replay')
    await expect(page.locator('#stream-state')).toHaveText('REPLAY')
    await expect(page.locator('#fkey-block')).toHaveCount(0)
    await expect(page.getByText('Run the fixed build')).toHaveCount(0)
    await page.locator('h1').click()
    await page.keyboard.press('f')
    await page.keyboard.press('F')
    await expect(page.locator('#stream-state')).toHaveText('REPLAY')
    await expect(page.locator('#fkey-block')).toHaveCount(0)
    expect(sent).toEqual([])
  })

  test('refuses no token and a wrong token, then F asks for the fixed build and the restart names it', async ({ page }, info) => {
    const bridge = await standIn(true)
    try {
      await goLive(page, bridge.port)
      await expect(page.locator('#fkey-press')).toBeEnabled()
      await expect(page.locator('#fkey-press')).toHaveText('Run the fixed build (F)')

      await page.locator('#fkey-press').click()
      await expect(page.locator('#fkey-answer')).toHaveText('Refused: no token, or a wrong one.')
      await page.locator('#fkey-token').fill('0'.repeat(64))
      await page.locator('#fkey-press').click()
      await expect(page.locator('#fkey-answer')).toHaveText('Refused: no token, or a wrong one.')

      // Typing the token (it holds f characters) must not press F.
      await page.locator('#fkey-token').fill('')
      await page.locator('#fkey-token').pressSequentially(token)
      expect(bridge.posts).toHaveLength(2)
      await page.locator('h1').click()
      await page.keyboard.press('f')
      await expect(page.locator('#fkey-answer')).toHaveText("Requested at virtual day 6.300000. The aged copy's next start runs the fixed build.")
      expect(bridge.posts.map((post) => post.token)).toEqual([undefined, '0'.repeat(64), token])
      expect(bridge.posts.every((post) => post.url === '/swap-fixed')).toBe(true)

      // A second press sends nothing more.
      await page.keyboard.press('f')
      await expect(page.locator('#fkey-answer')).toHaveText("Already requested. The aged copy's next start runs the fixed build.")
      expect(bridge.posts).toHaveLength(3)

      for (const response of bridge.open) {
        response.write(frame('twin', { twin: 'aged', state: 'STOPPED', pid: 4202, restarts: 0, exe_sha256: 'aaaaaaaaaaaa' }))
        response.write(frame('twin', { twin: 'aged', state: 'ALIVE', pid: 4303, restarts: 1, exe_sha256: 'bbbbbbbbbbbb' }))
      }
      await expect(page.locator('#fkey-restart')).toHaveText('Restarted on the fixed build. SHA-256 prefix bbbbbbbbbbbb, was aaaaaaaaaaaa.')
      await expect(page.locator('#aged-exe')).toHaveText('bbbbbbbbbbbb')
      expect(await page.evaluate(() => sessionStorage.getItem('longnight.swapToken'))).toBe(token)
      expect(page.url()).not.toContain(token)
      await expectNoSidewaysScroll(page)
      await expectAccessible(page)
      await shot(page, info.project.name, 'panel-fkey-live')
    } finally {
      await bridge.close()
    }
  })

  test('says no answer came when the bridge does not allow the preflight', async ({ page }) => {
    const bridge = await standIn(false)
    try {
      await goLive(page, bridge.port)
      await page.locator('#fkey-token').fill(token)
      await page.locator('#fkey-press').click()
      await expect(page.locator('#fkey-answer')).toHaveText('No answer from the bridge.')
      // The browser never sent the POST: the preflight stopped it.
      expect(bridge.posts).toEqual([])
    } finally {
      await bridge.close()
    }
  })
})

test.describe('Twin panel with reduced motion', () => {
  test.use({ reducedMotion: 'reduce' })
  test('opens on the last step with every fact on screen', async ({ page }, info) => {
    await page.goto('/panel?source=replay')
    await expect(page.locator('.panel-step[aria-current="step"]')).toContainText('Fixed build reached virtual day 3,652')
    await expect(page.locator('#aged-pid')).toHaveText('11280414')
    await expect(page.locator('#aged-state')).toHaveText('ENDED')
    await expect(page.locator('#panel-horizon')).toBeVisible()
    await expect(page.locator('#fault-day')).toHaveText('170.666667')
    await shot(page, info.project.name, 'panel-reduced-motion')
    await expectAccessible(page)
  })
})

test.describe('Judge guide', () => {
  test('keeps the terminal check available without the guest index', async ({ page }) => {
    await page.route('**/counted-3/index.json', (route) => route.fulfill({ status: 404 }))
    await page.goto('/judge')
    await page.locator('a[href="/evidence#counted-command"]').click()
    await expect(page.locator('#evidence-status')).toContainText('404')
    await expect(page.locator('#counted-command code')).toContainText('tools/verify_evidence.py --counted --runs')
    await page.goto('/?shutter=off')
    await expect(page.locator('#clock-source')).toContainText('REFERENCE MODEL')
  })

  test('checks the guest logs on the page and leads with the guest and the twins', async ({ page }, info) => {
    const problems = watch(page)
    await page.goto('/judge')
    await expect(page.locator('#judge-check')).toHaveText('✓ 15 of 15 QNX guest logs pass in this browser.', { timeout: 30_000 })
    await expect(page.locator('.stop h2 a').first()).toHaveAttribute('href', '/evidence#guest')
    await expect(page.locator('.stop h2 a').nth(1)).toHaveAttribute('href', '/panel')
    await expect(page.locator('#judge-source')).toContainText('15 counted logs. This guide and Evidence check all of them.')
    await expect(page.locator('#judge-source')).toContainText('Home switches to the model automatically if no guest replay passes.')
    await expect(page.locator('#judge-source')).toContainText('The Twin panel replays a separate development bench.')
    await expectNoSidewaysScroll(page)
    await shot(page, info.project.name, 'judge')
    await expectAccessible(page)
    expect(problems).toEqual([])
  })
})

test('every page carries its link preview tags and the image exists', async ({ page, request }) => {
  for (const path of ['/', '/evidence', '/judge', '/panel?source=replay']) {
    await page.goto(path === '/' ? '/?shutter=off' : path)
    await expect(page.locator('meta[property="og:image"]')).toHaveAttribute('content', /\/art\/og\.png$/)
    await expect(page.locator('meta[name="twitter:card"]')).toHaveAttribute('content', 'summary_large_image')
  }
  const image = await request.get('/art/og.png')
  expect(image.status()).toBe(200)
  expect(image.headers()['content-type']).toBe('image/png')
})
