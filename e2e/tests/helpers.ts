// Shared helpers for the MedRelay e2e specs: API login, demo reset, UI login via the demo cards, the demo
// quick-switch, waiting for map tiles, console-error capture and screenshot paths. Simulated data only.
import { expect, type APIRequestContext, type Page } from '@playwright/test'
import path from 'node:path'

export const API = '/api/v1'
export const SHOTS = path.resolve(__dirname, '..', '..', 'docs', 'screenshots')

export type DemoAccount = { email: string; name: string; role: string; facility_name: string | null; password: string }

let accountsCache: DemoAccount[] | null = null
export async function demoAccounts(request: APIRequestContext): Promise<DemoAccount[]> {
  if (accountsCache) return accountsCache
  const res = await request.get(`${API}/auth/demo-accounts`)
  expect(res.ok(), 'demo accounts available (DEMO_MODE=true)').toBeTruthy()
  accountsCache = (await res.json()) as DemoAccount[]
  return accountsCache
}

export async function account(request: APIRequestContext, email: string): Promise<DemoAccount> {
  const acc = (await demoAccounts(request)).find((a) => a.email === email)
  if (!acc) throw new Error(`demo account ${email} missing`)
  return acc
}

export async function apiToken(request: APIRequestContext, email: string): Promise<string> {
  const acc = await account(request, email)
  const res = await request.post(`${API}/auth/login`, { data: { email, password: acc.password } })
  expect(res.ok()).toBeTruthy()
  return ((await res.json()) as { access_token: string }).access_token
}

export const auth = (token: string) => ({ Authorization: `Bearer ${token}` })

/** POST /sim/reset as admin: back to the seeded Scenario 0 world. On Windows the reset deletes the working DB
 * file, which fails (500, WinError 32) while another request still holds a connection, so it is retried. */
export async function resetDemo(request: APIRequestContext): Promise<void> {
  const token = await apiToken(request, 'admin@medrelay.demo')
  let status = 0
  for (let attempt = 0; attempt < 6; attempt++) {
    const res = await request.post(`${API}/sim/reset`, { headers: auth(token), timeout: 120_000 })
    status = res.status()
    if (res.ok()) return
    await new Promise((r) => setTimeout(r, 1500))
  }
  expect(status, `reset failed: ${status}`).toBe(200)
}

/** Collects console errors and uncaught page errors. Ignores third-party tile failures (offline CI). */
export function trackConsole(page: Page): string[] {
  const errors: string[] = []
  page.on('console', (m) => {
    if (m.type() !== 'error') return
    const text = m.text()
    if (/tile\.openstreetmap\.org/.test(text) || /net::ERR_/.test(text)) return
    errors.push(`${page.url()} :: ${text}`)
  })
  page.on('pageerror', (e) => errors.push(`${page.url()} :: PAGEERROR ${e.message}`))
  return errors
}

/** Sign in from the login page by clicking a demo card. */
export async function loginWithDemoCard(page: Page, request: APIRequestContext, email: string): Promise<void> {
  const acc = await account(request, email)
  await page.goto('/login')
  await page
    .getByRole('button', { name: new RegExp(escapeRe(acc.name)) })
    .first()
    .click()
  await expect(page.getByRole('heading', { level: 1, name: 'Command Centre' })).toBeVisible()
}

/** Sign in without the UI (token in the persisted auth store), then open `to`. */
export async function loginFast(page: Page, request: APIRequestContext, email: string, to = '/'): Promise<void> {
  const acc = await account(request, email)
  const res = await request.post(`${API}/auth/login`, { data: { email, password: acc.password } })
  const out = (await res.json()) as { access_token: string; user: unknown }
  await page.goto('/login')
  await page.evaluate(
    ([token, user]) => localStorage.setItem('medrelay-auth', JSON.stringify({ state: { token, user }, version: 0 })),
    [out.access_token, out.user] as const,
  )
  await page.goto(to)
}

/** Demo quick-switch from the user menu: label is Admin, Officer, Pharmacist A, Pharmacist B, Warehouse, Auditor. */
export async function quickSwitch(page: Page, label: string): Promise<void> {
  await page.getByRole('button', { name: /^Account menu/ }).click()
  await page.getByRole('button', { name: new RegExp(`^${escapeRe(label)}\\b`) }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Command Centre' })).toBeVisible()
  await page.keyboard.press('Escape').catch(() => {})
}

/** Waits until the Leaflet tiles in view have loaded (or failed: offline runs still continue). */
export async function waitForTiles(page: Page, timeout = 20_000): Promise<void> {
  await page.locator('.leaflet-container').first().waitFor({ state: 'visible' })
  await page
    .waitForFunction(
      () => {
        const imgs = Array.from(document.querySelectorAll<HTMLImageElement>('.leaflet-tile-pane img.leaflet-tile'))
        return imgs.length > 0 && imgs.every((i) => i.complete)
      },
      undefined,
      { timeout },
    )
    .catch(() => {})
  await page.waitForTimeout(600) // tile fade-in
}

export async function settle(page: Page): Promise<void> {
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.waitForTimeout(400)
}

export function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
