// Demo script, steps 1-8, against the REAL backend + built SPA (simulated data only):
// 1 admin login via the demo card -> 2 Command Centre (A critical on X, B critical on Y, KPIs, map, briefing,
// top risks) -> 3 A x X medicine detail (forecast, stockout ~4 days, Why drivers) -> 4 Redistribution Studio
// (B->A for X with the constraint checklist; A->B for Y and C->B for Z) -> 5 Officer approves B->A (transfer note
// PDF) -> 6 Pharmacist B dispatches, Pharmacist A receives, audit log shows the steps -> Time Machine +7 days:
// A x X no longer CRITICAL -> 7 fever outbreak + 2 days: OUTBREAK signal/alert -> 8 Impact (three policies, or the
// friendly not-available state). Screenshots go to docs/screenshots (1366x900, light mode).
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import path from 'node:path'
import {
  API,
  apiToken,
  auth,
  loginWithDemoCard,
  quickSwitch,
  resetDemo,
  settle,
  SHOTS,
  trackConsole,
  waitForTiles,
} from './helpers'

type Ref = { id: number; label: string | null; name: string }
type Proposal = {
  id: number
  status: string
  medicine: Ref
  from_facility: Ref
  to_facility: Ref
  all_passed: boolean
  constraint_checks: { key: string; label: string; passed: boolean }[]
}
type Risk = { level: string; days_p50: number | null; days_of_cover: number | null }

/** Screenshot into docs/screenshots, after closing any toasts so they do not cover the page. */
async function shot(page: Page, name: string) {
  const dismiss = page.getByRole('button', { name: 'Dismiss', exact: true })
  for (let i = 0; i < 10 && (await dismiss.count()) > 0; i++)
    await dismiss
      .first()
      .click()
      .catch(() => {})
  await page.mouse.move(0, 0) // no hover state or tooltip in the capture
  await page.waitForTimeout(300)
  await page.screenshot({ path: path.join(SHOTS, name) })
}
/** A sidebar link by its exact name (other links on a page may contain the same words). */
const navLink = (page: Page, name: string) => page.getByRole('link', { name, exact: true }).first()

async function apiGet<T>(request: APIRequestContext, token: string, url: string): Promise<T> {
  const res = await request.get(`${API}${url}`, { headers: auth(token) })
  expect(res.ok(), `${url} -> ${res.status()}`).toBeTruthy()
  return (await res.json()) as T
}

/** Ids of the labelled demo entities (Facility A/B/C, Medicine X/Y/Z) from the API: nothing hard-coded. */
async function demoIds(request: APIRequestContext, token: string) {
  const facs = await apiGet<Ref[]>(request, token, '/facilities')
  const meds = await apiGet<Ref[]>(request, token, '/medicines')
  const f = (l: string) => facs.find((x) => x.label === l)!
  const m = (l: string) => meds.find((x) => x.label === l)!
  return { A: f('A'), B: f('B'), C: f('C'), X: m('X'), Y: m('Y'), Z: m('Z') }
}

function findProposal(list: Proposal[], med: Ref, from: Ref, to: Ref): Proposal | undefined {
  return list.find((p) => p.medicine.id === med.id && p.from_facility.id === from.id && p.to_facility.id === to.id)
}

test.describe.configure({ mode: 'serial' })

test('demo flow, steps 1-8', async ({ page, request }) => {
  test.setTimeout(420_000)
  const errors = trackConsole(page)
  await resetDemo(request)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const ids = await demoIds(request, admin)

  // ---- Step 1: admin login via the demo card
  await page.goto('/login')
  await expect(page.getByText('SIMULATED DATA').first()).toBeVisible()
  await expect(page.getByRole('button', { name: /Admin/ }).first()).toBeVisible()
  await settle(page)
  await shot(page, '01-login.png')
  await loginWithDemoCard(page, request, 'admin@medrelay.demo')

  // ---- Step 2: Command Centre
  const dash = await apiGet<{ kpis: Record<string, number> }>(request, admin, '/dashboard/summary')
  expect(dash.kpis.facilities_at_risk).toBeGreaterThan(0)
  expect(dash.kpis.critical_medicines).toBeGreaterThan(0)
  expect(dash.kpis.pending_approvals).toBeGreaterThan(0)
  const main = page.locator('main')
  for (const [label, key] of [
    ['Facilities at risk', 'facilities_at_risk'],
    ['Critical medicines', 'critical_medicines'],
    ['Pending approvals', 'pending_approvals'],
  ] as const) {
    // The KPI card is the element that holds both the label and the computed value.
    const card = main
      .locator('div, a')
      .filter({ has: page.getByText(label, { exact: true }) })
      .filter({ hasText: new RegExp(`(^|\\D)${dash.kpis[key]}(\\D|$)`) })
    await expect(card.last()).toBeVisible()
  }
  // Map markers (one per facility) and the briefing.
  const facilities = await apiGet<Ref[]>(request, admin, '/facilities')
  await expect(page.locator('path.mr-marker')).toHaveCount(facilities.length)
  await expect(page.getByText('AI briefing')).toBeVisible()
  await expect(main.getByText(/Facility A\)/).first()).toBeVisible()
  // Top risks: A critical on X, B critical on Y.
  const risksTable = main.locator('table').first()
  const rowAX = risksTable.locator('tr').filter({ hasText: 'Medicine X' }).filter({ hasText: ids.A.name })
  const rowBY = risksTable.locator('tr').filter({ hasText: 'Medicine Y' }).filter({ hasText: ids.B.name })
  await expect(rowAX).toContainText('CRITICAL')
  await expect(rowBY).toContainText('CRITICAL')
  await waitForTiles(page)
  await shot(page, '02-command-centre.png')

  // ---- Step 3: A x X medicine detail
  await rowAX.first().click()
  await expect(page).toHaveURL(new RegExp(`/medicine/${ids.A.id}/${ids.X.id}$`))
  const risk = (
    await apiGet<Risk[]>(request, admin, `/risks?facility_id=${ids.A.id}&medicine_id=${ids.X.id}&limit=1`)
  )[0]
  expect(risk.level).toBe('CRITICAL')
  expect(risk.days_p50).not.toBeNull()
  expect(risk.days_p50!).toBeGreaterThanOrEqual(2)
  expect(risk.days_p50!).toBeLessThanOrEqual(7) // "stockout in about 4 days"
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Medicine X')
  await expect(page.locator('.recharts-surface').first()).toBeVisible()
  await expect(main.getByText('Stockout (P50)', { exact: false }).first()).toBeVisible()
  await expect(main.getByText('Why?', { exact: true })).toBeVisible()
  const drivers = main.getByRole('list', { name: 'Drivers' }).first()
  await expect(drivers.locator('li').first()).toBeVisible()
  expect(await drivers.locator('li').count()).toBeGreaterThanOrEqual(3)
  await settle(page)
  await shot(page, '03-medicine-forecast.png')

  // Expiry Radar screenshot while the world is still the Scenario 0 baseline.
  await navLink(page, 'Expiry Radar').click()
  await expect(page.getByRole('heading', { level: 1, name: 'Expiry Radar' })).toBeVisible()
  await settle(page)
  await shot(page, '08-expiry-radar.png')

  // ---- Step 4: Redistribution Studio
  const open = await apiGet<Proposal[]>(request, admin, '/proposals?status=PROPOSED')
  const pBA = findProposal(open, ids.X, ids.B, ids.A)
  const pAB = findProposal(open, ids.Y, ids.A, ids.B)
  const pCB = findProposal(open, ids.Z, ids.C, ids.B)
  expect(pBA, 'proposal B -> A for Medicine X').toBeTruthy()
  expect(pAB, 'proposal A -> B for Medicine Y').toBeTruthy()
  expect(pCB, 'proposal C -> B for Medicine Z').toBeTruthy()
  expect(pBA!.all_passed).toBe(true)

  await navLink(page, 'Redistribution Studio').click()
  const list = page.getByRole('list', { name: 'Proposal list' })
  const item = (p: Proposal) =>
    list
      .getByRole('button')
      .filter({ hasText: p.medicine.name })
      .filter({ hasText: p.from_facility.name })
      .filter({ hasText: p.to_facility.name })
  await expect(item(pBA!).first()).toBeVisible()
  await expect(item(pAB!).first()).toBeVisible()
  await expect(item(pCB!).first()).toBeVisible()
  await item(pBA!).first().click()
  await expect(page).toHaveURL(new RegExp(`proposal=${pBA!.id}`))
  const checklist = main.getByRole('region', { name: 'Constraint checks' }).first()
  for (const c of pBA!.constraint_checks) await expect(checklist).toContainText(c.label)
  await waitForTiles(page)
  await settle(page)
  await shot(page, '04-studio-checklist.png')

  // ---- Step 5: Officer approves B -> A (quick switch), transfer note PDF downloads
  await quickSwitch(page, 'Officer')
  await page.goto(`/redistribution?proposal=${pBA!.id}`)
  const approve = main.getByRole('button', { name: 'Approve', exact: true })
  await expect(approve).toBeEnabled()
  const download = page.waitForEvent('download')
  await approve.click()
  const pdf = await download
  expect(pdf.suggestedFilename()).toMatch(/\.pdf$/)
  await expect(page.getByText('Transfer approved').first()).toBeVisible()
  // Approve the other two demo proposals through the API (Officer) so the board has more than one card.
  const officer = await apiToken(request, 'officer@medrelay.demo')
  for (const p of [pAB!, pCB!]) {
    const res = await request.post(`${API}/proposals/${p.id}/approve`, { headers: auth(officer) })
    expect(res.ok(), `approve ${p.id}: ${res.status()}`).toBeTruthy()
  }

  // ---- Step 6: Pharmacist B dispatches, Pharmacist A receives, audit log shows the steps
  await quickSwitch(page, 'Pharmacist B')
  await expect(main).toContainText(ids.B.name) // facility-focused subtitle / focus link
  await navLink(page, 'Transfers').click()
  const card = (p: Proposal) =>
    main.getByRole('article', { name: new RegExp(`${p.from_facility.name} → ${p.to_facility.name}`) })
  await card(pBA!).getByRole('button', { name: 'Dispatch' }).click()
  await expect(page.getByText('Transfer dispatched').first()).toBeVisible()
  await expect(main.getByRole('region', { name: /Dispatched/ })).toContainText(ids.A.name)

  await quickSwitch(page, 'Admin')
  await navLink(page, 'Transfers').click()
  await expect(card(pBA!)).toContainText(/In transit|Dispatched/i)
  await settle(page)
  await shot(page, '05-transfers-board.png')

  await quickSwitch(page, 'Pharmacist A')
  await navLink(page, 'Transfers').click()
  await card(pBA!).getByRole('button', { name: 'Receive' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await dialog
    .getByRole('button', { name: /Confirm receipt|Receive/ })
    .last()
    .click()
  await expect(page.getByText('Receipt confirmed').first()).toBeVisible()
  await expect(main.getByRole('region', { name: /Received/ })).toContainText(ids.A.name)

  await quickSwitch(page, 'Admin')
  await navLink(page, 'Audit log').click()
  const audit = main.locator('table')
  await expect(audit).toContainText(/approve/i)
  await expect(audit).toContainText(/dispatch/i)
  await expect(audit).toContainText(/receive/i)

  // Time Machine +7 days: A x X is no longer CRITICAL.
  await navLink(page, 'Scenario Lab').click()
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await main.getByRole('button', { name: '+7 days' }).click()
  await expect(main.getByText('16 Dec 2026').first()).toBeVisible({ timeout: 120_000 })
  const after = (
    await apiGet<Risk[]>(request, admin, `/risks?facility_id=${ids.A.id}&medicine_id=${ids.X.id}&limit=1`)
  )[0]
  expect(after?.level ?? 'LOW').not.toBe('CRITICAL')
  await settle(page)
  await shot(page, '06-time-machine.png')
  await page.goto(`/medicine/${ids.A.id}/${ids.X.id}`)
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Medicine X')
  await expect(main.locator('header, div').filter({ hasText: /^CRITICAL$/ })).toHaveCount(0)

  // ---- Step 7: fever outbreak + 2 days -> an OUTBREAK signal or alert appears
  await navLink(page, 'Scenario Lab').click()
  await main.getByRole('switch', { name: /Fever outbreak/ }).click()
  await expect(main.getByRole('switch', { name: /Fever outbreak/ })).toHaveAttribute('aria-checked', 'true', {
    timeout: 120_000,
  })
  for (const d of ['17 Dec 2026', '18 Dec 2026']) {
    await main.getByRole('button', { name: '+1 day', exact: true }).click()
    await expect(main.getByText(d).first()).toBeVisible({ timeout: 120_000 })
  }
  const alerts = await apiGet<{ type: string }[]>(request, admin, '/alerts?limit=100')
  const metrics = await apiGet<{ signals: { kind: string }[] }>(request, admin, '/models/metrics')
  expect(alerts.some((a) => a.type === 'OUTBREAK') || metrics.signals.some((s) => s.kind === 'OUTBREAK')).toBe(true)
  await navLink(page, 'Models').click()
  await expect(main.getByText('OUTBREAK').first()).toBeVisible()

  // ---- Step 8: Impact (after a reset, so the comparison starts from the Scenario 0 baseline)
  await resetDemo(request)
  await page.reload() // the reset happened through the API: drop cached queries so the header shows Scenario 0
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await navLink(page, 'Impact').click()
  await expect(page.getByRole('heading', { level: 1, name: 'Impact' })).toBeVisible()
  await expect(main.getByText('Simulated outcome on simulated data').first()).toBeVisible()
  const notAvailable = main.getByText('Impact simulator not available yet')
  const policies = main.getByText(/MedRelay/).first()
  await expect(notAvailable.or(policies)).toBeVisible({ timeout: 150_000 })
  if (!(await notAvailable.isVisible())) {
    await expect(main).toContainText(/Reactive/i)
    await expect(main).toContainText(/max-min|Static/i)
  }
  await settle(page)
  await shot(page, '07-impact.png')

  expect(errors, errors.join('\n')).toEqual([])
})
