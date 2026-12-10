// Page sweep against the REAL backend + built SPA (simulated data only): every sidebar page for the admin and for
// Pharmacist A renders without console errors, without the error screen and without horizontal overflow at
// 1366 px; at phone width (390 px) an officer can still reach Approve on a proposal. Starts from POST /sim/reset.
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { API, apiToken, auth, loginFast, resetDemo, settle, trackConsole } from './helpers'

type Ref = { id: number; label: string | null; name: string }
type Proposal = { id: number; medicine: Ref; from_facility: Ref; to_facility: Ref }

async function apiGet<T>(request: APIRequestContext, token: string, url: string): Promise<T> {
  const res = await request.get(`${API}${url}`, { headers: auth(token) })
  expect(res.ok(), `${url} -> ${res.status()}`).toBeTruthy()
  return (await res.json()) as T
}

async function labelled(request: APIRequestContext) {
  const token = await apiToken(request, 'admin@medrelay.demo')
  const facs = await apiGet<Ref[]>(request, token, '/facilities')
  const meds = await apiGet<Ref[]>(request, token, '/medicines')
  return {
    token,
    A: facs.find((f) => f.label === 'A')!,
    B: facs.find((f) => f.label === 'B')!,
    X: meds.find((m) => m.label === 'X')!,
  }
}

/** Horizontal overflow of the document (px beyond the viewport). */
const overflowX = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)

async function sweep(page: Page, paths: string[], tag: string) {
  const main = page.locator('main')
  for (const p of paths) {
    await page.goto(p)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await settle(page)
    await expect(main.getByText('Something went wrong')).toHaveCount(0)
    expect(await overflowX(page), `horizontal overflow on ${p}`).toBeLessThanOrEqual(1)
    // Full-page captures for a visual review (test-results/ is git-ignored).
    const name = p === '/' ? 'home' : p.replace(/^\//, '').replace(/[/?=]/g, '-')
    await page.screenshot({ path: test.info().outputPath(`${tag}-${name}.png`), fullPage: true })
  }
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async ({ request }) => {
  await resetDemo(request)
})

test('admin: every page renders cleanly at 1366 px', async ({ page, request }) => {
  test.setTimeout(300_000)
  const errors = trackConsole(page)
  const { A, X } = await labelled(request)
  await loginFast(page, request, 'admin@medrelay.demo', '/')
  await sweep(
    page,
    [
      '/',
      '/availability',
      '/expiry',
      '/time-machine',
      '/redistribution',
      '/transfers',
      '/procurement',
      '/impact',
      '/models',
      '/audit',
      '/settings',
      `/facilities/${A.id}`,
      `/medicine/${A.id}/${X.id}`,
    ],
    'admin',
  )
  expect(errors, errors.join('\n')).toEqual([])
})

test('pharmacist: every page renders cleanly at 1366 px, facility-focused', async ({ page, request }) => {
  test.setTimeout(300_000)
  const errors = trackConsole(page)
  const { A, X } = await labelled(request)
  await loginFast(page, request, 'pharmacist.a@medrelay.demo', '/')
  // The Command Centre subtitle names the pharmacist's own facility instead of "District view".
  await expect(page.locator('main')).toContainText(A.name)
  await expect(page.locator('main').getByText(/^District view/)).toHaveCount(0)
  await sweep(
    page,
    [
      '/',
      '/availability',
      '/expiry',
      '/time-machine',
      '/redistribution',
      '/transfers',
      '/procurement',
      '/impact',
      '/models',
      `/facilities/${A.id}`,
      `/medicine/${A.id}/${X.id}`,
    ],
    'pharmacist',
  )
  expect(errors, errors.join('\n')).toEqual([])
})

test('officer at phone width (390 px) can reach Approve', async ({ page, request }) => {
  const errors = trackConsole(page)
  await page.setViewportSize({ width: 390, height: 844 })
  const { token, A, B, X } = await labelled(request)
  const open = await apiGet<Proposal[]>(request, token, '/proposals?status=PROPOSED')
  const p = open.find((q) => q.medicine.id === X.id && q.from_facility.id === B.id && q.to_facility.id === A.id)!
  await loginFast(page, request, 'officer@medrelay.demo', `/redistribution?proposal=${p.id}`)
  await expect(page.getByRole('heading', { level: 1, name: 'Redistribution Studio' })).toBeVisible()
  const approve = page.locator('main').getByRole('button', { name: 'Approve', exact: true })
  await approve.scrollIntoViewIfNeeded()
  await expect(approve).toBeVisible()
  await expect(approve).toBeInViewport()
  await expect(approve).toBeEnabled()
  const box = await approve.boundingBox()
  expect(box!.x).toBeGreaterThanOrEqual(0)
  expect(box!.x + box!.width).toBeLessThanOrEqual(390)
  expect(box!.height).toBeGreaterThanOrEqual(36) // touch target
  expect(await overflowX(page)).toBeLessThanOrEqual(1)

  await page.goto('/transfers')
  await expect(page.getByRole('heading', { level: 1, name: 'Transfers' })).toBeVisible()
  await settle(page)
  expect(await overflowX(page)).toBeLessThanOrEqual(1)
  expect(errors, errors.join('\n')).toEqual([])
})

test('dark mode and Tamil: calm inverted map tiles, translated strings, no raw i18n keys', async ({
  page,
  request,
}) => {
  test.setTimeout(180_000)
  const errors = trackConsole(page)
  const { A, X } = await labelled(request)
  await loginFast(page, request, 'admin@medrelay.demo', '/')
  await expect(page.locator('.leaflet-tile-pane .mr-map-tiles').first()).toBeAttached()
  const lightFilter = await page
    .locator('.leaflet-tile-pane .mr-map-tiles')
    .first()
    .evaluate((el) => getComputedStyle(el).filter)
  expect(lightFilter).toContain('grayscale')
  await page.getByRole('button', { name: 'Dark mode' }).click()
  await expect(page.locator('html')).toHaveClass(/dark/)
  const darkFilter = await page
    .locator('.leaflet-tile-pane .mr-map-tiles')
    .first()
    .evaluate((el) => getComputedStyle(el).filter)
  expect(darkFilter).toContain('invert')
  await settle(page)
  await page.screenshot({ path: test.info().outputPath('dark-home.png') })
  await page.getByRole('button', { name: 'Light mode' }).click()

  await page.getByRole('button', { name: 'தமிழ்' }).click()
  await expect(page.locator('html')).toHaveAttribute('lang', 'ta')
  const rawKey =
    /\b(?:wf|command|nav|why|checks|impact|common|topbar|expiry|sim|models|audit|settings)\.[a-zA-Z]+(?:\.[a-zA-Z]+)*\b/
  for (const p of ['/', '/redistribution', '/transfers', '/expiry', '/time-machine', `/medicine/${A.id}/${X.id}`]) {
    await page.goto(p)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await settle(page)
    const text = await page.locator('body').innerText()
    expect(text.match(rawKey)?.[0] ?? null, `raw i18n key on ${p}`).toBeNull()
    expect(text, `untranslated interpolation on ${p}`).not.toContain('{{')
  }
  await page.screenshot({ path: test.info().outputPath('tamil-medicine.png') })
  await page.getByRole('button', { name: 'English' }).click()
  expect(errors, errors.join('\n')).toEqual([])
})

test('maps survive quick navigation (no Leaflet errors when a page with a map unmounts early)', async ({
  page,
  request,
}) => {
  test.setTimeout(180_000)
  const errors = trackConsole(page)
  const { token, A, B, X } = await labelled(request)
  const open = await apiGet<Proposal[]>(request, token, '/proposals?status=PROPOSED')
  const p = open.find((q) => q.medicine.id === X.id && q.from_facility.id === B.id && q.to_facility.id === A.id)!
  await loginFast(page, request, 'admin@medrelay.demo', '/')
  await page.goto(`/redistribution?proposal=${p.id}`)
  await expect(page.locator('.leaflet-container').first()).toBeAttached()
  for (let i = 0; i < 8; i++) {
    // In-app navigation (like the demo): the map mounts, its data and first fit land, then the user leaves.
    for (const to of ['Command Centre', 'Redistribution Studio']) {
      await page.getByRole('link', { name: to, exact: true }).first().click()
      await page.locator('.leaflet-container').first().waitFor({ state: 'attached' })
      await page.waitForTimeout(i * 40) // leave at different moments of the map's first fit
      await page.getByRole('link', { name: 'Transfers', exact: true }).first().click()
      await expect(page.getByRole('heading', { level: 1, name: 'Transfers' })).toBeVisible()
    }
  }
  expect(errors, errors.join('\n')).toEqual([])
})

test('an approver can cancel an APPROVED transfer from the board (reason required)', async ({ page, request }) => {
  const errors = trackConsole(page)
  await resetDemo(request)
  const { token, A, B, X } = await labelled(request)
  const open = await apiGet<Proposal[]>(request, token, '/proposals?status=PROPOSED')
  const p = open.find((q) => q.medicine.id === X.id && q.from_facility.id === B.id && q.to_facility.id === A.id)!
  const officer = await apiToken(request, 'officer@medrelay.demo')
  expect((await request.post(`${API}/proposals/${p.id}/approve`, { headers: auth(officer) })).ok()).toBeTruthy()

  await loginFast(page, request, 'officer@medrelay.demo', '/transfers')
  const main = page.locator('main')
  const card = main.getByRole('article', { name: new RegExp(`${p.from_facility.name} → ${p.to_facility.name}`) })
  await card.getByRole('button', { name: 'Cancel transfer' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  const confirm = dialog.getByRole('button', { name: 'Cancel transfer' })
  await confirm.click() // without a reason: nothing is sent, the dialog stays open
  await expect(dialog).toBeVisible()
  expect((await apiGet<{ status: string }>(request, token, `/proposals/${p.id}`)).status).toBe('APPROVED')
  await dialog.getByRole('textbox').fill('E2E check: stock found locally (simulated)')
  await confirm.click()
  await expect(page.getByText('Transfer cancelled').first()).toBeVisible()
  await expect(card).toHaveCount(0)
  const after = await apiGet<{ status: string }>(request, token, `/proposals/${p.id}`)
  expect(after.status).toBe('CANCELLED')
  await resetDemo(request)
  expect(errors, errors.join('\n')).toEqual([])
})
