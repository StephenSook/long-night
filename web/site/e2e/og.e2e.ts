import { expect, test } from '@playwright/test'

/**
 * Writes public/art/og.png, the 1200x630 link preview image. It is built from two real
 * frames of this site: the clock on the failure day of a QNX guest log, and the twin
 * panel after the recorded restart. Run it after a build, then build again:
 *
 *   OG_WRITE=1 npm run e2e -- og.e2e.ts --project=chromium-1440
 */
test.use({ deviceScaleFactor: 2 })

test('writes the link preview image from real frames', async ({ page }, info) => {
  test.skip(!process.env.OG_WRITE || info.project.name !== 'chromium-1440', 'Set OG_WRITE=1 to rewrite the image.')

  await page.goto('/?shutter=off')
  await expect(page.locator('#clock-source')).toHaveText('REPLAY · QNX GUEST LOG')
  await page.locator('#jump').click()
  await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
  await page.locator('#machine').scrollIntoViewIfNeeded()
  await page.waitForTimeout(1500)
  await expect(page.locator('#twin-aged-chip')).toHaveAttribute('data-state', 'ALIVE')
  await expect(page.locator('#twin-stamp')).toHaveClass(/show/)
  const clock = await page.locator('#machine .machine-screen').screenshot()

  await page.goto('/panel?source=replay')
  // The committed image shows the watchdog bench after its restart. Pick it, so a rewrite shows the same frames.
  await page.locator('#bench-picker button', { hasText: 'Twin bench with the watchdog test' }).click()
  await page.locator('.panel-step').nth(3).click()
  await expect(page.locator('#aged-pid')).toHaveText('22392864')
  await expect(page.locator('#aged-state')).toHaveText('ALIVE')
  const twins = await page.locator('.panel-twins').screenshot()

  // Compose on a page of this site, so the card uses the site's own fonts and colours.
  await page.goto('/judge')
  await page.evaluate(async ([clockShot, twinShot]) => {
    document.body.innerHTML = `
      <div id="card" style="position:fixed;inset:0 auto auto 0;width:1200px;height:630px;overflow:hidden;background:#14204a;color:#f5ecd7;font-family:var(--body)">
        <div style="position:absolute;left:0;top:0;width:520px;height:630px;background:#f2a541;color:#0b0e1a;padding:44px 40px;box-sizing:border-box;display:flex;flex-direction:column;gap:18px">
          <div style="display:inline-flex;align-items:center;gap:10px;align-self:flex-start;padding:8px 16px 8px 10px;border-radius:10px;background:#0b0e1a;color:#f5ecd7;font:800 26px/1 var(--display);font-stretch:75%;letter-spacing:.04em;text-transform:uppercase;transform:rotate(-1.5deg)"><img src="/art/mark.svg" width="30" height="30" alt="">Long Night</div>
          <div style="align-self:flex-start;padding:5px 12px;border-radius:999px;background:#0b0e1a;color:#f5ecd7;font:600 13px/1.3 var(--mono);letter-spacing:.04em;text-transform:uppercase">For engineers who keep ventilators running</div>
          <div style="font:800 112px/.88 var(--display);font-stretch:75%;letter-spacing:-.02em">See the day it <span style="display:inline-block;margin-top:6px;padding:0 14px 8px;border-radius:10px;background:#0b0e1a;color:#ffc247;transform:rotate(-1.5deg)">breaks.</span></div>
          <div style="margin-top:auto;font:500 21px/1.35 var(--body)">A test program lives months of virtual time in a QNX guest. A real-time copy keeps going.</div>
          <div style="align-self:flex-start;padding:5px 10px;border:2px dashed #0b0e1a;border-radius:6px;font:600 13px/1.3 var(--mono)">Prototype, not for real-world use. Not a medical device.</div>
        </div>
        <div style="position:absolute;left:556px;top:34px;width:610px">
          <div style="font:600 13px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px">Replay of a QNX guest log · Planted defect</div>
          <img src="${clockShot}" alt="" style="display:block;width:480px;border:4px solid #0b0e1a;border-radius:18px;box-shadow:8px 8px 0 #0b0e1a">
        </div>
        <div style="position:absolute;left:640px;top:386px;width:526px">
          <div style="font:600 13px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase;margin-bottom:8px;text-align:right">The recorded QNX bench shows the aged copy back with a new PID. Line shapes are illustrative.</div>
          <img src="${twinShot}" alt="" style="display:block;width:526px;border-radius:10px;box-shadow:8px 8px 0 #0b0e1a">
        </div>
      </div>`
    document.body.style.cssText = 'margin:0;background:#14204a'
    await Promise.all(Array.from(document.images, (image) => image.decode()))
    await document.fonts.ready
  }, [clock, twins].map((buffer) => `data:image/png;base64,${buffer.toString('base64')}`))
  await expect(page.locator('#card')).toContainText('Planted defect')
  await page.waitForTimeout(300)
  await page.screenshot({ path: 'public/art/og.png', clip: { x: 0, y: 0, width: 1200, height: 630 }, scale: 'css' })
})
