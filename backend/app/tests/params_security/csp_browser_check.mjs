// CSP check of the REAL built SPA in a real browser (installed Microsoft Edge, headless, temporary profile).
// Loads every route as the admin and reports Content-Security-Policy violations, console errors, page errors
// and whether the OpenStreetMap tiles of the network map loaded. Simulated data only.
//
// Prerequisites (see docs/params/security.md, "Reproduce"):
//   frontend: npm ci && npm run build      e2e: npm ci      backend serving the build on MEDRELAY_URL
// Run:  node backend/app/tests/params_security/csp_browser_check.mjs      (exit code 1 on any finding)
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const e2eDir = process.env.E2E_DIR ?? path.resolve(here, '..', '..', '..', '..', 'e2e')
const require = createRequire(path.join(e2eDir, 'package.json'))
const { chromium } = require('@playwright/test')

const BASE = process.env.MEDRELAY_URL ?? 'http://127.0.0.1:8201'
const API = `${BASE}/api/v1`

async function json(url, init) {
  const res = await fetch(url, init)
  if (!res.ok) throw new Error(`${url} -> ${res.status}`)
  return { body: await res.json(), headers: res.headers }
}

const accounts = (await json(`${API}/auth/demo-accounts`)).body
const admin = accounts.find((a) => a.role === 'ADMIN')
const login = (await json(`${API}/auth/login`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ email: admin.email, password: admin.password }),
})).body
const authz = { Authorization: `Bearer ${login.access_token}` }
const facilities = (await json(`${API}/facilities`, { headers: authz })).body
const medicines = (await json(`${API}/medicines`, { headers: authz })).body
const A = facilities.find((f) => f.label === 'A')
const X = medicines.find((m) => m.label === 'X')

const routes = ['/', '/availability', '/expiry', '/time-machine', '/redistribution', '/transfers', '/procurement',
  '/impact', '/models', '/methodology', '/data', '/audit', '/settings', `/facilities/${A.id}`, `/medicine/${A.id}/${X.id}`, '/no-such-page']

const browser = await chromium.launch({ channel: 'msedge', headless: true }) // fresh temporary profile
const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, locale: 'en-IN' })
await context.addInitScript(() => {
  window.__csp = []
  document.addEventListener('securitypolicyviolation', (e) => {
    window.__csp.push({ directive: e.violatedDirective, blocked: e.blockedURI, source: e.sourceFile, line: e.lineNumber,
      sample: e.sample })
  })
})
const page = await context.newPage()
const consoleErrors = []
const pageErrors = []
const tiles = { ok: 0, failed: 0 }
let current = ''
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(`${current} :: ${m.text()}`) })
page.on('pageerror', (e) => pageErrors.push(`${current} :: ${e.message}`))
page.on('response', (r) => {
  if (r.url().startsWith('https://tile.openstreetmap.org/')) r.ok() ? tiles.ok++ : tiles.failed++
})

const results = []
async function visit(route, check) {
  current = route
  const res = await page.goto(BASE + route, { waitUntil: 'load' })
  await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {})
  await page.waitForTimeout(700)
  let extra = {}
  try {
    extra = check ? await check() : {}
  } catch (e) {
    extra = { check_error: String(e.message ?? e).split('\n')[0] }
    await page.screenshot({ path: path.join(process.env.SHOT_DIR ?? here, `csp-${route.replace(/\W+/g, '_')}.png`) })
  }
  const violations = await page.evaluate(() => window.__csp.splice(0))
  results.push({ route, status: res?.status(), csp: res?.headers()['content-security-policy'] ? 'present' : 'MISSING',
    violations, ...extra })
}

// 1) Signed out: the login page, then the one-click demo login (a demo card) under the CSP.
await visit('/login', async () => {
  await page.getByRole('button', { name: new RegExp(admin.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')) }).first().click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 30_000 })
  await page.getByRole('heading', { level: 1, name: 'Command Centre' }).waitFor({ timeout: 30_000 })
  return { demo_login: new URL(page.url()).pathname }
})
// 2) Every route as the admin.
for (const route of routes) {
  await visit(route, route === '/' ? async () => {
    await page.locator('.leaflet-container').first().waitFor({ timeout: 20_000 })
    await page.waitForFunction(() => document.querySelectorAll('.leaflet-tile-pane img.leaflet-tile-loaded').length > 0,
      undefined, { timeout: 30_000 }).catch(() => {})
    const loaded = await page.locator('.leaflet-tile-pane img.leaflet-tile-loaded').count()
    return { map_tiles_loaded: loaded }
  } : undefined)
}
await context.close()
await browser.close()

const totalViolations = results.reduce((n, r) => n + r.violations.length, 0)
const summary = { base: BASE, routes: results.length, csp_violations: totalViolations, console_errors: consoleErrors.length,
  page_errors: pageErrors.length, tile_responses: tiles, results, consoleErrors, pageErrors }
console.log(JSON.stringify(summary, null, 2))
const mapOk = (results.find((r) => r.route === '/')?.map_tiles_loaded ?? 0) > 0 && tiles.ok > 0
process.exit(totalViolations === 0 && consoleErrors.length === 0 && pageErrors.length === 0 && mapOk ? 0 : 1)
