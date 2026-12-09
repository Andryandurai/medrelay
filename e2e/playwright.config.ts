// Playwright config for the MedRelay end-to-end specs. Uses the INSTALLED Microsoft Edge (channel "msedge"):
// no browser downloads. Start the backend serving the built SPA first (see README.md in this folder):
//   cd frontend; npm run build
//   cd backend; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
// then: cd e2e; npx playwright test
import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  // The specs share one simulated world (POST /sim/reset at the start of each spec), so they run one at a time.
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  outputDir: './test-results',
  use: {
    baseURL: process.env.MEDRELAY_URL ?? 'http://127.0.0.1:8000',
    channel: 'msedge',
    headless: true,
    viewport: { width: 1366, height: 900 },
    colorScheme: 'light',
    locale: 'en-IN',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    acceptDownloads: true,
    actionTimeout: 20_000,
    navigationTimeout: 30_000,
  },
})
