import { defineConfig, devices } from '@playwright/test'

const port = 4173
const desk = { width: 1440, height: 900 }
const phone = { width: 390, height: 844 }

/** Browser checks against the built site: axe, layout at desk and phone sizes, Chromium and WebKit. */
export default defineConfig({
  testDir: 'e2e',
  testMatch: '**/*.e2e.ts',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: 'list',
  outputDir: 'test-results',
  timeout: 45_000,
  use: { baseURL: `http://127.0.0.1:${port}` },
  webServer: {
    command: `npm run preview -- --port ${port} --strictPort --host 127.0.0.1`,
    url: `http://127.0.0.1:${port}/`,
    reuseExistingServer: !process.env.CI,
  },
  projects: [
    { name: 'chromium-1440', use: { ...devices['Desktop Chrome'], viewport: desk } },
    { name: 'webkit-1440', use: { ...devices['Desktop Safari'], viewport: desk } },
    { name: 'chromium-390', use: { ...devices['Pixel 7'], viewport: phone } },
    { name: 'webkit-390', use: { ...devices['iPhone 14'], viewport: phone } },
  ],
})
