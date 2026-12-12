import { expect, test, type Page } from '@playwright/test'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * The F key against real bridges, run by tests/guest/fkey_panel.py (playwright.live.config.ts).
 * Each test writes what the panel showed and what the bridge answered (status and JSON body)
 * to LN_LIVE_OUT, with screenshots. Nothing here prints or records the token: only which
 * kind of token the press sent.
 */

function must(name: string): string {
  const value = process.env[name]
  if (!value) throw new Error(`set ${name}`)
  return value
}

const out = (name: string) => join(must('LN_LIVE_OUT'), name)
const saveJson = (name: string, data: unknown) => writeFileSync(out(name), `${JSON.stringify(data, null, 1)}\n`)
const isSwap = (url: string, method: string) => method === 'POST' && new URL(url).pathname === '/swap-fixed'

type Press = { case: string; sent: string; status: number | null; body: unknown; panel: string }

/** Presses the button (or F) and returns the bridge's answer, or null status when the fetch never got one. */
async function press(page: Page, label: string, sent: string, act: () => Promise<void>, shown: string | RegExp): Promise<Press> {
  let answered: { status: number; body: unknown } | null = null
  const onResponse = async (response: import('@playwright/test').Response) => {
    if (!isSwap(response.url(), response.request().method())) return
    answered = { status: response.status(), body: await response.json().catch(() => null) }
  }
  page.on('response', onResponse)
  await act()
  await expect(page.locator('#fkey-answer')).toHaveText(shown, { timeout: 30_000 })
  // Every press but one the bridge never answered waits for the answer's body as well.
  const unanswered = typeof shown === 'string' && shown.startsWith('No answer')
  await expect.poll(() => answered !== null || unanswered, { timeout: 10_000 }).toBe(true)
  page.off('response', onResponse)
  const result = answered as { status: number; body: unknown } | null
  return { case: label, sent, status: result?.status ?? null, body: result?.body ?? null,
    panel: (await page.locator('#fkey-answer').textContent()) ?? '' }
}

/** A live panel on this Mac shows the guest's date. Screenshots also show virtual days, so the
 * date block is hidden in them: nothing public pairs a real clock with the virtual one (4.6(i)). */
async function hideGuestDate(page: Page) {
  await page.addStyleTag({ content: '#guest-date-block { visibility: hidden !important; }' })
}

async function connectTo(page: Page, bridge: string) {
  await page.goto('/panel?source=replay')
  await hideGuestDate(page)
  await page.locator('#panel-setup summary').click()
  await page.locator('#bridge-address').fill(bridge)
  await page.locator('#bridge-form button').click()
  await expect(page.locator('#stream-state')).toHaveText('LIVE', { timeout: 30_000 })
}

test('replay: no F control and an F press sends nothing', async ({ page }) => {
  const sent: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/swap-fixed') sent.push(request.method())
  })
  await page.goto('/panel?source=replay')
  await expect(page.locator('#stream-state')).toHaveText('REPLAY')
  await page.locator('h1').click()
  await page.keyboard.press('f')
  await page.keyboard.press('F')
  await page.waitForTimeout(1500)
  const blocks = await page.locator('#fkey-block').count()
  const buttons = await page.getByText('Run the fixed build').count()
  await page.screenshot({ path: out('replay-press.png'), fullPage: true })
  saveJson('replay.json', { page: '/panel?source=replay', stream_state: await page.locator('#stream-state').textContent(),
    keys_pressed: ['f', 'F'], fkey_blocks: blocks, fixed_build_buttons: buttons, swap_requests_sent: sent.length })
  expect([blocks, buttons, sent.length]).toEqual([0, 0, 0])
})

test('cors: the browser presses F only through a bridge that answers its preflight', async ({ page }) => {
  const token = readFileSync(must('LN_CORS_TOKEN_FILE'), 'utf8').trim()
  const results: Record<string, unknown>[] = []
  for (const [label, bridge, shown] of [
    ['before: lnbridge without the preflight', must('LN_CORS_OLD'), 'No answer from the bridge.'],
    ['after: lnbridge with the preflight', must('LN_CORS_NEW'), /^Requested at virtual day 6\.300000\./],
  ] as const) {
    await connectTo(page, bridge)
    await page.locator('#fkey-token').fill(token)
    const failed: string[] = []
    const onFailed = (request: import('@playwright/test').Request) => {
      if (isSwap(request.url(), request.method())) failed.push(request.failure()?.errorText ?? 'failed')
    }
    page.on('requestfailed', onFailed)
    const result = await press(page, label, 'the bench token', () => page.locator('#fkey-press').click(), shown)
    page.off('requestfailed', onFailed)
    const name = label.startsWith('before') ? 'cors-before.png' : 'cors-after.png'
    await page.screenshot({ path: out(name), fullPage: true })
    results.push({ ...result, post_failed_in_browser: failed.length > 0, screenshot: name })
  }
  saveJson('cors.json', { page_origin: new URL(page.url()).origin, presses: results })
})

test('bench: F pressed in the panel reaches warpd and the restart runs the fixed build', async ({ page, request }) => {
  const bridge = process.env.LN_BRIDGE ?? 'http://127.0.0.1:8091'
  const fixed = must('LN_FIXED_PREFIX')
  const faulty = must('LN_FAULTY_PREFIX')
  // Wait for this run's bench to say it waits for F (fkey_panel.py writes LN_GO_FILE then),
  // so the browser never presses on a bench it did not start.
  const go = must('LN_GO_FILE')
  await expect.poll(() => existsSync(go), { timeout: 20 * 60_000, intervals: [1_000] }).toBe(true)
  // Both copies ALIVE on the guest, through the host's forward.
  await expect.poll(async () => {
    try {
      const response = await request.get(`${bridge}/snapshot.json`, { timeout: 5_000 })
      if (!response.ok()) return ''
      const twins = ((await response.json()).twins ?? []) as { twin: string; state: string }[]
      return ['rt', 'aged'].map((name) => twins.find((t) => t.twin === name)?.state ?? '-').join(' ')
    } catch {
      return ''
    }
  }, { timeout: 20 * 60_000, intervals: [2_000] }).toBe('ALIVE ALIVE')
  const token = readFileSync(must('LN_TOKEN_FILE'), 'utf8').trim()

  if (bridge === 'http://127.0.0.1:8091') {
    // The panel's own default: served from this Mac it connects there by itself.
    await page.goto('/panel')
    await hideGuestDate(page)
    await expect(page.locator('#stream-state')).toHaveText('LIVE', { timeout: 30_000 })
  } else {
    await connectTo(page, bridge)
  }
  await expect(page.locator('#aged-state')).toHaveText('ALIVE')
  await expect(page.locator('#fkey-press')).toBeEnabled()
  const before = { aged_exe: await page.locator('#aged-exe').textContent(),
    aged_restarts: await page.locator('#aged-restarts').textContent() }

  const presses: Press[] = []
  await page.locator('#fkey-token').fill('')
  presses.push(await press(page, 'red: no token', 'no token header', () => page.locator('#fkey-press').click(),
    'Refused: no token, or a wrong one.'))
  await page.screenshot({ path: out('red-no-token.png'), fullPage: true })
  await page.locator('#fkey-token').fill('0'.repeat(64))
  presses.push(await press(page, 'red: wrong token', 'a wrong token (64 zeros)',
    () => page.locator('#fkey-press').click(), 'Refused: no token, or a wrong one.'))
  await page.screenshot({ path: out('red-wrong-token.png'), fullPage: true })

  await page.locator('#fkey-token').fill(token)
  await page.locator('h1').click()
  await page.screenshot({ path: out('press-ready.png'), fullPage: true })
  presses.push(await press(page, 'green: F key with the bench token', 'the bench token',
    () => page.keyboard.press('f'), /^Requested at virtual day \d+\.\d+\. The aged copy's next start runs the fixed build\.$/))
  await page.screenshot({ path: out('press.png'), fullPage: true })

  // The aged copy faults on its planted day, SLM restarts it, and the restart runs ventd-fixed.
  await expect(page.locator('#fkey-restart')).toBeVisible({ timeout: 40 * 60_000 })
  await page.screenshot({ path: out('restart.png'), fullPage: true })
  const restart = {
    panel: await page.locator('#fkey-restart').textContent(),
    aged_exe: await page.locator('#aged-exe').textContent(),
    aged_restarts: await page.locator('#aged-restarts').textContent(),
    fault_day: await page.locator('#fault-day').textContent(),
    fixed_prefix: fixed, faulty_prefix: faulty,
  }
  saveJson('answers.json', { page_origin: new URL(page.url()).origin, guest_date_hidden_in_screenshots: true,
    before, presses, restart })
  expect(presses.map((p) => p.status)).toEqual([403, 403, 200])
  expect(before.aged_exe).toBe(faulty)
  expect(restart.aged_exe).toBe(fixed)
  expect(restart.panel).toBe(`Restarted on the fixed build. SHA-256 prefix ${fixed}, was ${faulty}.`)
})
