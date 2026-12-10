// Analytics screens against the REAL backend + built SPA (simulated data only). Every expected value is read from the
// API response the page itself received, so nothing is hard-coded:
// copilot (availability answer with cards) -> what-if on A x X (demand x1.5 raises P(stock-out)) -> Studio
// "Alternatives considered" for B -> A (X) with a reason per donor -> Models calibration + backtest viewer -> How it
// works engine cards with live numbers -> Data & trust (audit chain intact, stock_count template, dry-run upload with
// a validation report) -> Impact (both baselines, then the 20-replication intervals) -> Transfers trip plan after the
// Scenario 0 transfers are approved (vans + savings). Then a sweep of the new screens for the admin and Pharmacist A
// at 1366 px and 390 px, and dark mode + Tamil + reduced motion. Screenshots 11-18 go to docs/screenshots
// (1366x900, light, after a reset, admin).
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { API, apiToken, auth, loginFast, resetDemo, settle, SHOTS, trackConsole, waitForTiles } from './helpers'

type Ref = { id: number; label: string | null; name: string }
type Proposal = {
  id: number
  medicine: Ref
  from_facility: Ref
  to_facility: Ref
  alternatives?: { reason_key: string; facility: Ref | null }[]
}

async function apiGet<T>(request: APIRequestContext, token: string, url: string): Promise<T> {
  const res = await request.get(`${API}${url}`, { headers: auth(token) })
  expect(res.ok(), `${url} -> ${res.status()}`).toBeTruthy()
  return (await res.json()) as T
}

async function demoIds(request: APIRequestContext, token: string) {
  const facs = await apiGet<Ref[]>(request, token, '/facilities')
  const meds = await apiGet<Ref[]>(request, token, '/medicines')
  const f = (l: string) => facs.find((x) => x.label === l)!
  const m = (l: string) => meds.find((x) => x.label === l)!
  return { A: f('A'), B: f('B'), C: f('C'), X: m('X'), Y: m('Y'), Z: m('Z') }
}

async function scenario0(request: APIRequestContext, token: string) {
  const ids = await demoIds(request, token)
  const open = await apiGet<Proposal[]>(request, token, '/proposals?status=PROPOSED')
  const find = (med: Ref, from: Ref, to: Ref) =>
    open.find((p) => p.medicine.id === med.id && p.from_facility.id === from.id && p.to_facility.id === to.id)
  const pBA = find(ids.X, ids.B, ids.A)
  const pAB = find(ids.Y, ids.A, ids.B)
  const pCB = find(ids.Z, ids.C, ids.B)
  expect(pBA && pAB && pCB, 'Scenario 0 proposals B->A (X), A->B (Y), C->B (Z)').toBeTruthy()
  return { ids, pBA: pBA!, pAB: pAB!, pCB: pCB! }
}

/** Horizontal overflow of the document (px beyond the viewport). */
const overflowX = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)

/** Scrolls the window so the element's top sits just below the sticky ribbon + top bar. */
async function scrollToTop(loc: Locator, offset = 104) {
  await loc.evaluate((el, off) => {
    const top = el.getBoundingClientRect().top + window.scrollY - off
    window.scrollTo({ top: Math.max(0, top), behavior: 'instant' as ScrollBehavior })
  }, offset)
}

/** Viewport screenshot into docs/screenshots, without toasts or hover state. */
async function shot(page: Page, name: string) {
  const dismiss = page.getByRole('button', { name: 'Dismiss', exact: true })
  for (let i = 0; i < 10 && (await dismiss.count()) > 0; i++)
    await dismiss
      .first()
      .click()
      .catch(() => {})
  await page.mouse.move(0, 0)
  await page.waitForTimeout(400)
  await page.screenshot({ path: path.join(SHOTS, name) })
}

const pct = (s: string) => Number.parseFloat(s.replace(/[^\d.]/g, ''))

const REASON_LABEL: Record<string, string> = {
  OWN_RISK: 'Own risk',
  SAFETY_STOCK: 'Safety stock',
  NO_SURPLUS: 'No surplus',
  ROUTE_CLOSED: 'Route closed',
  DISTANCE: 'Distance',
  COLD_CHAIN: 'Cold chain',
  SHELF_LIFE: 'Shelf life',
  USABLE_BEFORE_EXPIRY: 'Usable before expiry',
  HIGHER_COST: 'Higher cost',
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async ({ request }) => {
  await resetDemo(request)
})

test('copilot: "Where can Facility A get Medicine X?" gets an availability answer with result cards', async ({
  page,
  request,
}) => {
  const errors = trackConsole(page)
  await loginFast(page, request, 'admin@medrelay.demo', '/')
  await expect(page.getByRole('heading', { level: 1, name: 'Command Centre' })).toBeVisible()
  await page.getByRole('button', { name: 'Ask MedRelay', exact: true }).first().click()
  const drawer = page.getByRole('dialog', { name: 'Ask MedRelay' })
  await expect(drawer).toBeVisible()
  const box = drawer.getByRole('textbox', { name: 'Your question' })
  await expect(box).toBeFocused()
  await box.fill('Where can Facility A get Medicine X?')
  const asked = page.waitForResponse((r) => r.url().includes('/copilot/ask') && r.request().method() === 'POST')
  await box.press('Enter')
  const res = await asked
  expect(res.ok()).toBeTruthy()
  const answer = (await res.json()) as { intent: string; cards: { type: string; title: string }[]; text: string }
  expect(answer.intent).toBe('availability')
  expect(answer.cards.length).toBeGreaterThan(0)
  expect(answer.cards.some((c) => c.type === 'availability')).toBe(true)

  // The answer text and one card per API card; the availability card is labelled "Shareable stock".
  await expect(drawer.getByText('Where to get stock', { exact: true }).first()).toBeVisible()
  await expect(drawer.getByText(answer.text.slice(0, 40), { exact: false }).first()).toBeVisible()
  const results = drawer.getByRole('list', { name: 'Results' }).last()
  await expect(results.getByRole('article')).toHaveCount(answer.cards.length)
  for (const c of answer.cards) await expect(results.getByRole('article', { name: c.title, exact: true })).toBeVisible()
  await expect(results.getByText('Shareable stock').first()).toBeVisible()
  // "How I answered" discloses the read-only tools that were called.
  await expect(drawer.getByText('How I answered').last()).toBeVisible()
  // Frame the capture on the question, the answer text and the first cards.
  await drawer
    .getByText('Where can Facility A get Medicine X?', { exact: true })
    .last()
    .evaluate((el) => {
      el.scrollIntoView({ block: 'start', behavior: 'instant' as ScrollBehavior })
      el.closest('.overflow-y-auto')?.scrollBy(0, -16) // keep the whole question bubble in view
    })
  await settle(page)
  await shot(page, '11-copilot.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('what-if on A x X: demand x1.5 raises the stock-out probability', async ({ page, request }) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const { A, X } = await demoIds(request, admin)
  const first = page.waitForResponse((r) => r.url().includes('/whatif/risk') && r.ok(), { timeout: 60_000 })
  await loginFast(page, request, 'admin@medrelay.demo', `/medicine/${A.id}/${X.id}`)
  await expect(page.getByRole('heading', { level: 1 })).toContainText(X.name)
  await first
  const panel = page.locator('[data-tour="tour-whatif"]')
  await expect(panel).toBeVisible()
  const slider = panel.getByRole('slider', { name: 'Demand multiplier' })
  await scrollToTop(panel)

  const scenario = page.waitForResponse(
    (r) => r.url().includes('/whatif/risk') && /[?&]demand_mult=1\.5(&|$)/.test(r.url()),
    { timeout: 60_000 },
  )
  await slider.fill('1.5')
  const res = await scenario
  expect(res.ok()).toBeTruthy()
  const out = (await res.json()) as {
    baseline: { p_stockout_7d: number }
    scenario: { p_stockout_7d: number }
    inputs: { demand_mult: number }
  }
  expect(out.inputs.demand_mult).toBe(1.5)
  expect(out.scenario.p_stockout_7d).toBeGreaterThan(out.baseline.p_stockout_7d)

  // The table shows today vs the scenario; the scenario cell is the higher one.
  const table = panel.getByRole('table', { name: 'What if…?' })
  const row = table.getByRole('row').filter({ has: page.getByRole('rowheader', { name: /Stock-out within 7 days/ }) })
  const cells = row.getByRole('cell')
  // Wait until the scenario column shows the x1.5 answer (within rounding), then compare it with today.
  await expect
    .poll(async () => Math.abs(pct(await cells.nth(1).innerText()) - out.scenario.p_stockout_7d * 100), {
      timeout: 20_000,
    })
    .toBeLessThan(1)
  const today = pct(await cells.nth(0).innerText())
  const scen = pct(await cells.nth(1).innerText())
  expect(Math.abs(today - out.baseline.p_stockout_7d * 100)).toBeLessThan(1)
  expect(scen).toBeGreaterThan(today)
  await slider.blur()
  await settle(page)
  await scrollToTop(panel)
  await shot(page, '15-whatif.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('Studio: "Alternatives considered" lists every other donor of B -> A (X) with its reason', async ({
  page,
  request,
}) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const { ids, pBA } = await scenario0(request, admin)
  const detail = await apiGet<Proposal>(request, admin, `/proposals/${pBA.id}`)
  const alts = detail.alternatives ?? []
  expect(alts.length, 'the optimiser compared other donors').toBeGreaterThan(0)

  await loginFast(page, request, 'admin@medrelay.demo', `/redistribution?proposal=${pBA.id}`)
  await expect(page.getByRole('heading', { level: 1, name: 'Redistribution Studio' })).toBeVisible()
  const panel = page.getByRole('region', { name: 'Alternatives considered' })
  await expect(panel).toBeVisible()
  await expect(panel).toContainText('Chosen donor')
  await expect(panel).toContainText(ids.B.name)
  const items = panel.getByRole('list', { name: 'Donors not chosen' }).getByRole('listitem')
  await expect(items).toHaveCount(alts.length)
  for (let i = 0; i < alts.length; i++) {
    const a = alts[i]
    await expect(items.nth(i)).toContainText(REASON_LABEL[a.reason_key] ?? a.reason_key)
    if (a.facility) await expect(items.nth(i)).toContainText(a.facility.name)
  }
  // The optimiser strip states the CP-SAT result next to the map (network roles).
  await expect(page.getByRole('region', { name: 'Optimiser transparency for the latest engine run' })).toBeVisible()
  await waitForTiles(page)
  await settle(page)
  await scrollToTop(panel, 120)
  await shot(page, '13-studio-alternatives.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('Models: calibration diagram and the backtest viewer (A x X) render from the API', async ({ page, request }) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const { A, X } = await demoIds(request, admin)
  const bt = page.waitForResponse((r) => r.url().includes(`/models/backtest/${A.id}/${X.id}`), { timeout: 60_000 })
  await loginFast(page, request, 'admin@medrelay.demo', '/models')
  await expect(page.getByRole('heading', { level: 1, name: 'Models' })).toBeVisible()
  const backtest = (await (await bt).json()) as { folds: unknown[]; candidates: unknown[] }
  expect(backtest.folds.length).toBeGreaterThan(0)

  const cal = page.locator('[data-tour="tour-models-calibration"]')
  await expect(cal).toBeVisible()
  await expect(cal.getByRole('img', { name: 'By quantile' })).toBeVisible()
  const calTable = cal.getByRole('table', { name: 'Are the bands honest? Calibration' })
  await expect(calTable).toBeVisible()
  for (const q of ['P10', 'P50', 'P90']) await expect(calTable).toContainText(q)
  await cal.getByRole('tab', { name: 'By lead day' }).click()
  await expect(cal.getByRole('img', { name: 'By lead day' })).toBeVisible()
  await cal.getByRole('tab', { name: 'By quantile' }).click()

  const viewer = page.locator('#backtest')
  await expect(viewer.locator('figure')).toHaveCount(backtest.folds.length)
  await expect(
    viewer.getByText(/significantly better than seasonal naive|Significance test not available/i).first(),
  ).toBeVisible()
  const board = viewer.getByRole('table', { name: 'Candidate scoreboard' })
  await expect(board).toBeVisible()
  await expect(board.locator('tbody tr')).toHaveCount(backtest.candidates.length)
  // The honest negative: per-series selection ties the class rule.
  await expect(page.getByText(/ties the simple class rule/).first()).toBeVisible()
  await settle(page)
  await scrollToTop(page.getByRole('region', { name: 'Are the bands honest? Calibration' }), 108)
  await shot(page, '12-models-calibration.png')

  // Deep link from a medicine detail backtest card: the viewer opens on that series (B x Y here).
  const { B, Y } = await demoIds(request, admin)
  const linked = page.waitForResponse((r) => r.url().includes(`/models/backtest/${B.id}/${Y.id}`), { timeout: 60_000 })
  await page.goto(`/models?facility_id=${B.id}&medicine_id=${Y.id}#backtest`)
  expect((await linked).ok()).toBeTruthy()
  await expect(viewer.locator('figure').first()).toBeInViewport()
  expect(errors, errors.join('\n')).toEqual([])
})

test('How it works: one engine card per engine, each with live numbers', async ({ page, request }) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const meth = await apiGet<{ engines: { key: string; name: string }[] }>(request, admin, '/methodology')
  expect(meth.engines.length).toBeGreaterThan(0)
  await loginFast(page, request, 'admin@medrelay.demo', '/methodology')
  await expect(page.getByRole('heading', { level: 1, name: 'How it works' })).toBeVisible()
  const grid = page.locator('[data-tour="tour-methodology"]')
  const cards = grid.getByRole('article')
  await expect(cards).toHaveCount(meth.engines.length)
  for (const e of meth.engines) {
    const card = grid.getByRole('article', { name: e.name, exact: true })
    await expect(card).toBeVisible()
    await expect(card).toContainText(/\d/) // live numbers from the latest run
  }
  await expect(grid.getByText('Live numbers (latest run)').first()).toBeVisible()
  await expect(page.getByText('Method notes: the honest negatives')).toBeVisible()
  await settle(page)
  await scrollToTop(grid, 110)
  await shot(page, '16-methodology.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('Data & trust: audit chain intact, stock_count template and a dry-run upload with a validation report', async ({
  page,
  request,
}) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const verify = await apiGet<{ ok: boolean }>(request, admin, '/audit/verify')
  expect(verify.ok).toBe(true)

  await loginFast(page, request, 'admin@medrelay.demo', '/data?tab=integrity')
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  const card = page.locator('[data-tour="tour-audit-verify"]')
  await expect(card).toBeVisible()
  await expect(card.getByText('Chain intact').first()).toBeVisible()

  await page.getByRole('tab', { name: 'Uploads' }).click()
  await expect(page).toHaveURL(/tab=uploads/)
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download Stock count template' }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/stock_count.*\.csv$/)
  const template = fs.readFileSync((await file.path())!, 'utf8').replace(/^﻿/, '')
  const lines = template.split(/\r?\n/).filter((l) => l.trim() !== '')
  expect(lines[0]).toContain('facility_code')
  expect(lines.length).toBeGreaterThan(1)
  // A small CSV: the header, one valid row from the template, and one row with an unknown facility code.
  const header = lines[0].split(',')
  const bad = lines[1].split(',')
  bad[header.indexOf('facility_code')] = 'NO-SUCH-FACILITY'
  const csv = [lines[0], lines[1], bad.join(',')].join('\n') + '\n'

  const validated = page.waitForResponse(
    (r) => /\/uploads\/stock_count(\?|$)/.test(r.url()) && r.request().method() === 'POST',
    { timeout: 60_000 },
  )
  await page.getByLabel(/Choose a Stock count CSV/).setInputFiles({
    name: 'e2e-stock-count.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(csv, 'utf8'),
  })
  const res = await validated
  expect(res.ok(), `upload -> ${res.status()}`).toBeTruthy()
  const report = (await res.json()) as {
    id: number
    status: string
    applicable: boolean
    rows: { row: number; status: string; errors?: { code: string }[] }[]
  }
  expect(report.rows.length).toBe(2)
  expect(report.applicable).toBe(false)
  const errRow = report.rows.find((r) => (r.errors ?? []).length > 0)
  expect(errRow, 'the unknown facility row is an error').toBeTruthy()

  const heading = page.getByRole('heading', { name: `Validation report · upload #${report.id}` })
  await expect(heading).toBeVisible()
  await expect(page.getByText(errRow!.errors![0].code).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Apply upload' })).toBeDisabled()
  // Nothing was applied: the chain is still intact and the badge says so in the header.
  await expect(page.getByText('Chain intact').first()).toBeVisible()
  await settle(page)
  await scrollToTop(heading, 130)
  await shot(page, '17-data-trust.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('Impact: both baselines first, then the replication intervals', async ({ page, request }) => {
  test.setTimeout(300_000)
  const errors = trackConsole(page)
  await resetDemo(request)
  const r20 = page.waitForResponse((r) => r.url().includes('/sim/impact') && /[?&]replications=20(&|$)/.test(r.url()), {
    timeout: 240_000,
  })
  await loginFast(page, request, 'admin@medrelay.demo', '/impact')
  await expect(page.getByRole('heading', { level: 1, name: 'Impact' })).toBeVisible()
  const main = page.locator('main')
  await expect(main.getByText('Simulated outcome on simulated data').first()).toBeVisible()
  // The single replay: the strong baseline (static max-min) first, then reactive ordering.
  await expect(main.getByText(/than static max-min, the strong baseline/).first()).toBeVisible({ timeout: 150_000 })
  await expect(main.getByText(/Reactive ordering \(weak baseline\)/).first()).toBeVisible()
  // The 20-replication run is CPU-heavy on a small server, so it starts only when asked.
  await main.getByRole('button', { name: 'Show uncertainty (20 replications)' }).click()

  const res = await r20
  expect(res.ok(), `R=20 -> ${res.status()}`).toBeTruthy()
  const data = (await res.json()) as { replications: { count: number }; paired: Record<string, unknown> }
  expect(data.replications.count).toBe(20)
  expect(Object.keys(data.paired)).toEqual(
    expect.arrayContaining(['MEDRELAY_vs_REACTIVE', 'MEDRELAY_vs_STATIC_MAXMIN']),
  )
  await expect(main.getByText(/better in \d+ of 20 replications/).first()).toBeVisible({ timeout: 60_000 })
  const paired = page.locator('[data-tour="tour-impact-uncertainty"]')
  await expect(paired).toContainText('vs static max-min (strong baseline)')
  await expect(paired).toContainText('vs reactive ordering (weak baseline)')
  await settle(page)
  await page.waitForTimeout(1200) // bar growth
  await scrollToTop(page.getByRole('region', { name: 'Is the difference real? Paired comparison' }), 108)
  await shot(page, '18-impact-intervals.png')
  expect(errors, errors.join('\n')).toEqual([])
})

test('Transfers trip plan: after the Scenario 0 transfers are approved, vans and savings are shown', async ({
  page,
  request,
}) => {
  const errors = trackConsole(page)
  await resetDemo(request)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const { pBA, pAB, pCB } = await scenario0(request, admin)
  const officer = await apiToken(request, 'officer@medrelay.demo')
  for (const p of [pBA, pAB, pCB]) {
    const res = await request.post(`${API}/proposals/${p.id}/approve`, { headers: auth(officer) })
    expect(res.ok(), `approve ${p.id}: ${res.status()}`).toBeTruthy()
  }
  const planned = page.waitForResponse((r) => r.url().includes('/routing/plan') && r.ok(), { timeout: 90_000 })
  await loginFast(page, request, 'admin@medrelay.demo', '/transfers?view=plan')
  await expect(page.getByRole('heading', { level: 1, name: 'Transfers' })).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Trip plan' })).toHaveAttribute('aria-selected', 'true')
  const plan = (await (await planned).json()) as {
    include_proposed: boolean
    vehicles: { vehicle: { code: string } }[]
    savings: { inr: number; km: number }
    solver: { proved_optimal?: boolean }
    baseline: { method: string }
  }
  expect(plan.include_proposed).toBe(false)
  expect(plan.vehicles.length).toBeGreaterThan(0)
  const main = page.locator('main')
  for (const v of plan.vehicles)
    await expect(main.getByRole('button', { name: new RegExp(v.vehicle.code) }).first()).toBeVisible()
  await expect(main.getByRole('list', { name: /^Ordered stops of / }).first()).toBeVisible()
  if (plan.savings.inr > 0) await expect(main.getByText(/saves .+\(.+%\)/).first()).toBeVisible()
  await expect(main.getByText(plan.baseline.method.slice(0, 30), { exact: false }).first()).toBeVisible()
  await expect(
    main.getByText(plan.solver.proved_optimal ? 'Proven optimal' : 'Best plan found (no optimality bound)').first(),
  ).toBeVisible()
  await waitForTiles(page)
  await settle(page)
  await shot(page, '14-trip-plan.png')
  await resetDemo(request)
  expect(errors, errors.join('\n')).toEqual([])
})

const ANALYTICS_SCREENS = (A: Ref, X: Ref, proposalId: number) => [
  '/methodology',
  '/data',
  '/data?tab=uploads',
  '/data?tab=integrity',
  '/models',
  '/impact',
  '/transfers?view=plan',
  `/redistribution?proposal=${proposalId}`,
  `/medicine/${A.id}/${X.id}`,
  `/facilities/${A.id}`,
]

async function sweepAnalyticsScreens(page: Page, paths: string[], tag: string) {
  const main = page.locator('main')
  for (const p of paths) {
    await page.goto(p)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await settle(page)
    await expect(main.getByText('Something went wrong')).toHaveCount(0)
    expect(await overflowX(page), `${tag}: horizontal overflow on ${p}`).toBeLessThanOrEqual(1)
    const name = p.replace(/^\//, '').replace(/[/?=&]/g, '-') || 'home'
    await page.screenshot({ path: test.info().outputPath(`${tag}-${name}.png`), fullPage: true })
  }
  // The provenance drawer (GET /trace) opens from the medicine detail and fits the viewport.
  const medicine = paths.find((p) => p.startsWith('/medicine/'))!
  await page.goto(medicine)
  await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
  const traced = page.waitForResponse((r) => r.url().includes('/trace/'))
  await page
    .getByRole('button', { name: /^Trace how this was computed/ })
    .first()
    .click()
  const trace = page.getByRole('dialog', { name: /How this was computed/ })
  await expect(trace).toBeVisible()
  expect((await traced).ok()).toBeTruthy()
  await expect(trace.getByText('Simulated data', { exact: false }).first()).toBeVisible()
  await settle(page)
  expect(await overflowX(page), `${tag}: overflow with the trace drawer open`).toBeLessThanOrEqual(1)
  await page.screenshot({ path: test.info().outputPath(`${tag}-trace.png`) })
  await page.keyboard.press('Escape')
  await expect(trace).toHaveCount(0)

  // The copilot drawer fits the viewport and answers.
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
  await page.keyboard.press('Control+/')
  const drawer = page.getByRole('dialog', { name: 'Ask MedRelay' })
  await expect(drawer).toBeVisible()
  const asked = page.waitForResponse((r) => r.url().includes('/copilot/ask'))
  await drawer.getByRole('textbox', { name: 'Your question' }).fill('Which medicines are at risk?')
  await drawer.getByRole('textbox', { name: 'Your question' }).press('Enter')
  expect((await asked).ok()).toBeTruthy()
  await expect(drawer.getByText('How I answered').last()).toBeVisible()
  expect(await overflowX(page), `${tag}: overflow with the copilot open`).toBeLessThanOrEqual(1)
  const box = await drawer.boundingBox()
  const vw = page.viewportSize()!.width
  expect(box!.x).toBeGreaterThanOrEqual(0)
  expect(box!.x + box!.width).toBeLessThanOrEqual(vw + 1)
  // The close button is not hidden under the SIMULATED DATA ribbon.
  const close = drawer.getByRole('button', { name: /close/i }).first()
  const ribbonH = await page.evaluate(
    () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--mr-ribbon-h')) * 16,
  )
  expect((await close.boundingBox())!.y).toBeGreaterThanOrEqual(ribbonH - 1)
  await page.screenshot({ path: test.info().outputPath(`${tag}-copilot.png`) })
  await page.keyboard.press('Escape')
}

for (const [who, email] of [
  ['admin', 'admin@medrelay.demo'],
  ['pharmacist', 'pharmacist.a@medrelay.demo'],
] as const) {
  for (const width of [1366, 390]) {
    test(`new screens: ${who} at ${width} px, no console errors and no overflow`, async ({ page, request }) => {
      test.setTimeout(300_000)
      const errors = trackConsole(page)
      await page.setViewportSize({ width, height: width > 500 ? 900 : 844 })
      const admin = await apiToken(request, 'admin@medrelay.demo')
      const { ids, pBA } = await scenario0(request, admin)
      await loginFast(page, request, email, '/')
      const paths = ANALYTICS_SCREENS(ids.A, ids.X, pBA.id)
      if (who === 'admin') paths.push('/audit') // the audit log needs audit:read
      await sweepAnalyticsScreens(page, paths, `${who}-${width}`)
      expect(errors, errors.join('\n')).toEqual([])
    })
  }
}

test('new screens in dark mode, Tamil and reduced motion: readable, translated, nothing animating', async ({
  page,
  request,
}) => {
  test.setTimeout(300_000)
  const errors = trackConsole(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const { ids, pBA } = await scenario0(request, admin)
  await loginFast(page, request, 'admin@medrelay.demo', '/')
  await page.getByRole('button', { name: 'Dark mode' }).click()
  await expect(page.locator('html')).toHaveClass(/dark/)
  await page.getByRole('button', { name: 'தமிழ்' }).click()
  await expect(page.locator('html')).toHaveAttribute('lang', 'ta')
  const rawKey =
    /\b(?:wf|command|nav|why|checks|impact|common|topbar|expiry|sim|models|audit|settings|copilot|copilotLauncher|whatif|fcBacktest|dqTrust|dataTrust|methodology|trace|palette|tour)\.[a-zA-Z]+(?:\.[a-zA-Z_]+)*\b/
  for (const p of ANALYTICS_SCREENS(ids.A, ids.X, pBA.id)) {
    await page.goto(p)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await settle(page)
    const text = await page.locator('body').innerText()
    expect(text.match(rawKey)?.[0] ?? null, `raw i18n key on ${p}`).toBeNull()
    expect(text, `untranslated interpolation on ${p}`).not.toContain('{{')
    // Reduced motion: no CSS animation or transition is still running a visible duration.
    const moving = await page.evaluate(() =>
      document
        .getAnimations()
        .filter((a) => a.playState === 'running')
        .map((a) => {
          const t = a.effect?.getComputedTiming()
          return {
            name: (a as CSSAnimation).animationName ?? a.constructor.name,
            d: Number(t?.duration ?? 0),
            it: t?.iterations,
          }
        })
        .filter((a) => a.d > 1 || a.it === Infinity),
    )
    expect(moving, `animations under reduced motion on ${p}`).toEqual([])
    // Dark mode: body text keeps a light colour on the dark canvas.
    const fg = await page.evaluate(() => getComputedStyle(document.querySelector('main')!).color)
    const [r, g, b] = fg
      .match(/\d+(\.\d+)?/g)!
      .slice(0, 3)
      .map(Number)
    expect((r + g + b) / 3, `dark-mode text colour on ${p}`).toBeGreaterThan(150)
    await page.screenshot({
      path: test.info().outputPath(`dark-ta-${p.replace(/^\//, '').replace(/[/?=&]/g, '-')}.png`),
      fullPage: true,
    })
  }
  await page.getByRole('button', { name: 'English' }).click()
  await page.getByRole('button', { name: 'Light mode' }).click()
  expect(errors, errors.join('\n')).toEqual([])
})
