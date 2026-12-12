import { defineConfig, devices } from '@playwright/test'

/**
 * The F key against a real bridge (tests/guest/fkey_panel.py runs it; never CI).
 * The page is served from http://localhost, the origin a bench operator's panel has,
 * so the bridge's preflight and Origin rules are the ones a real press meets.
 */
const port = 4175

export default defineConfig({
  testDir: 'e2e',
  testMatch: '**/*.live.ts',
  workers: 1,
  retries: 0,
  reporter: 'list',
  outputDir: 'test-results/live',
  timeout: 45 * 60_000,
  use: { baseURL: `http://localhost:${port}`, viewport: { width: 1440, height: 900 } },
  webServer: {
    command: `npm run preview -- --port ${port} --strictPort --host localhost`,
    url: `http://localhost:${port}/panel`,
    reuseExistingServer: false,
  },
  projects: [{ name: 'chromium-live', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } }],
})
