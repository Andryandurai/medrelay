// RBAC against the REAL backend + built SPA (simulated data only): a pharmacist cannot approve (no Approve button,
// API 403) and an auditor cannot change anything (no edit / approve / dispatch / time-machine controls, API 403 on
// every write it tries). Starts from POST /sim/reset (Scenario 0).
import { expect, test, type APIRequestContext } from '@playwright/test'
import { API, apiToken, auth, loginFast, resetDemo, settle, trackConsole } from './helpers'

type Ref = { id: number; label: string | null; name: string }
type Proposal = { id: number; status: string; medicine: Ref; from_facility: Ref; to_facility: Ref; qty: number }

async function apiGet<T>(request: APIRequestContext, token: string, url: string): Promise<T> {
  const res = await request.get(`${API}${url}`, { headers: auth(token) })
  expect(res.ok(), `${url} -> ${res.status()}`).toBeTruthy()
  return (await res.json()) as T
}

/** The seeded B -> A proposal for Medicine X (ids looked up through the API, nothing hard-coded). */
async function proposalBtoA(request: APIRequestContext, token: string): Promise<Proposal> {
  const facs = await apiGet<Ref[]>(request, token, '/facilities')
  const meds = await apiGet<Ref[]>(request, token, '/medicines')
  const A = facs.find((f) => f.label === 'A')!
  const B = facs.find((f) => f.label === 'B')!
  const X = meds.find((m) => m.label === 'X')!
  const open = await apiGet<Proposal[]>(request, token, '/proposals?status=PROPOSED')
  const p = open.find((q) => q.medicine.id === X.id && q.from_facility.id === B.id && q.to_facility.id === A.id)
  expect(p, 'seeded proposal B -> A for Medicine X').toBeTruthy()
  return p!
}

test.describe.configure({ mode: 'serial' })

test.beforeAll(async ({ request }) => {
  await resetDemo(request)
})

test('a pharmacist cannot approve: no Approve button and the API answers 403', async ({ page, request }) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const p = await proposalBtoA(request, admin)

  const pharm = await apiToken(request, 'pharmacist.a@medrelay.demo')
  const res = await request.post(`${API}/proposals/${p.id}/approve`, { headers: auth(pharm) })
  expect(res.status()).toBe(403)
  const rej = await request.post(`${API}/proposals/${p.id}/reject`, { headers: auth(pharm), data: { reason: 'test' } })
  expect(rej.status()).toBe(403)

  await loginFast(page, request, 'pharmacist.a@medrelay.demo', `/redistribution?proposal=${p.id}`)
  const main = page.locator('main')
  await expect(page.getByRole('heading', { level: 1, name: 'Redistribution Studio' })).toBeVisible()
  // The proposal (it involves the pharmacist's own facility A) is visible, but without approval controls.
  await expect(main.getByText(p.to_facility.name).first()).toBeVisible()
  await settle(page)
  await expect(main.getByRole('button', { name: 'Approve', exact: true })).toHaveCount(0)
  await expect(main.getByRole('button', { name: 'Reject', exact: true })).toHaveCount(0)
  // The sidebar hides the audit log and the top bar hides the time machine.
  await expect(page.getByRole('link', { name: 'Audit log', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '+1 day', exact: true })).toHaveCount(0)

  // Still PROPOSED after the refused attempts.
  const after = await apiGet<Proposal>(request, admin, `/proposals/${p.id}`)
  expect(after.status).toBe('PROPOSED')
  expect(errors, errors.join('\n')).toEqual([])
})

test('an auditor cannot edit: read-only UI and 403 on every write', async ({ page, request }) => {
  const errors = trackConsole(page)
  const admin = await apiToken(request, 'admin@medrelay.demo')
  const p = await proposalBtoA(request, admin)
  const auditor = await apiToken(request, 'auditor@medrelay.demo')
  const h = { headers: auth(auditor) }

  const writes: [string, Promise<{ status(): number }>][] = [
    ['approve', request.post(`${API}/proposals/${p.id}/approve`, h)],
    ['reject', request.post(`${API}/proposals/${p.id}/reject`, { ...h, data: { reason: 'audit test' } })],
    ['edit qty', request.patch(`${API}/proposals/${p.id}`, { ...h, data: { qty: Math.max(1, p.qty - 1) } })],
    ['dispatch', request.post(`${API}/transfers/${p.id}/dispatch`, h)],
    ['cancel', request.post(`${API}/transfers/${p.id}/cancel`, { ...h, data: { reason: 'audit test' } })],
    ['sim advance', request.post(`${API}/sim/advance?days=1`, h)],
    ['sim reset', request.post(`${API}/sim/reset`, h)],
    ['settings', request.put(`${API}/settings`, { ...h, data: {} })],
    ['recompute', request.post(`${API}/engine/recompute`, h)],
  ]
  for (const [what, call] of writes) expect((await call).status(), what).toBe(403)

  // The auditor can read the audit log...
  const audit = await request.get(`${API}/audit?limit=5`, h)
  expect(audit.ok()).toBeTruthy()

  // ...and sees the Studio without any action buttons or the quantity editor.
  await loginFast(page, request, 'auditor@medrelay.demo', `/redistribution?proposal=${p.id}`)
  const main = page.locator('main')
  await expect(page.getByRole('heading', { level: 1, name: 'Redistribution Studio' })).toBeVisible()
  await expect(main.getByText(p.to_facility.name).first()).toBeVisible()
  await settle(page)
  for (const name of ['Approve', 'Reject', 'Save quantity']) {
    await expect(main.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
  await expect(page.getByRole('button', { name: '+1 day', exact: true })).toHaveCount(0)

  await page.goto('/transfers')
  await expect(page.getByRole('heading', { level: 1, name: 'Transfers' })).toBeVisible()
  await settle(page)
  for (const name of ['Dispatch', 'Receive', 'Cancel transfer']) {
    await expect(main.getByRole('button', { name, exact: true })).toHaveCount(0)
  }

  await page.goto('/audit')
  await expect(page.getByRole('heading', { level: 1, name: 'Audit log' })).toBeVisible()
  await expect(main.locator('table')).toBeVisible()

  const after = await apiGet<Proposal>(request, admin, `/proposals/${p.id}`)
  expect(after.status).toBe('PROPOSED')
  expect(errors, errors.join('\n')).toEqual([])
})
