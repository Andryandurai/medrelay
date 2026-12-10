// Page-level tests for the workflow screens (Redistribution Studio URL sync, Transfers board receive flow,
// Procurement Planner budget default + Create PO). The Leaflet map is mocked (it does not run in jsdom).
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Proposal, User } from '@/api/types'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import Procurement from '@/pages/Procurement'
import Redistribution from '@/pages/Redistribution'
import Transfers from '@/pages/Transfers'

vi.mock('@/components/NetworkMap', () => ({
  default: ({ arcs }: { arcs?: unknown[] }) => <div data-testid="map">map with {arcs?.length ?? 0} arc</div>,
  NetworkMap: () => <div data-testid="map" />,
}))

const fac = (id: number, label: string | null, name = `Facility ${label}`) => ({
  id,
  code: `F${id}`,
  name,
  label,
  lat: 11,
  lon: 78,
})
const med = {
  id: 1,
  code: 'M1',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'capsule',
}

function proposal(over: Partial<Proposal>): Proposal {
  return {
    id: 1,
    run_id: 'r1',
    medicine: med,
    from_facility: fac(2, 'B'),
    to_facility: fac(1, 'A'),
    batch: null,
    qty: 120,
    packs: 12,
    status: 'PROPOSED',
    score: 0.5,
    value_inr: 2400,
    waste_avoided_inr: 1800,
    shortfall_covered_units: 120,
    distance_km: 18,
    travel_minutes: 35,
    constraint_checks: [
      { key: 'donor_safety', label: 'Donor keeps its safety stock', passed: true, detail: '', values: {} },
    ],
    all_passed: true,
    solver: 'CP-SAT',
    source: 'ENGINE',
    receiver_level: 'HIGH',
    requires_admin: false,
    created_by_name: null,
    approved_by_name: null,
    reason: null,
    created_sim_date: '2026-12-01',
    approved_sim_date: null,
    dispatched_sim_date: null,
    eta_sim_date: null,
    received_sim_date: null,
    received_qty: null,
    mismatch: false,
    allowed_actions: [],
    ...over,
  }
}

const officer: User = {
  id: 2,
  email: 'officer@medrelay.demo',
  name: 'Officer',
  title: '',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['procurement:manage', 'proposal:approve', 'proposal:create'],
} as User

type Call = { url: string; method: string; body: unknown }
function mockApi(handler: (path: string, method: string, url: URL) => unknown) {
  const calls: Call[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = new URL(String(input), 'http://localhost')
    const method = init?.method ?? 'GET'
    calls.push({ url: url.pathname + url.search, method, body: init?.body ? JSON.parse(String(init.body)) : undefined })
    const out = handler(url.pathname.replace('/api/v1', ''), method, url)
    if (out === undefined) return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 })
    return new Response(JSON.stringify(out), { status: 200 })
  })
  return calls
}

function LocationProbe() {
  const loc = useLocation()
  return <output data-testid="loc">{loc.search}</output>
}

function renderAt(path: string, element: React.ReactNode, route: string) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path={route}
            element={
              <>
                {element}
                <LocationProbe />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

beforeEach(() => useAuth.setState({ token: 'tok', user: officer }))
afterEach(() => vi.restoreAllMocks())

describe('Redistribution Studio page', () => {
  it('lists proposals most urgent first and syncs the selection with ?proposal=', async () => {
    const a = proposal({ id: 7, receiver_level: 'HIGH', score: 4266.4 })
    const b = proposal({
      id: 8,
      receiver_level: 'CRITICAL',
      score: 0.4,
      from_facility: fac(3, 'C'),
      allowed_actions: ['approve'],
    })
    const calls = mockApi((path) => {
      if (path === '/proposals') return [a, b]
      if (path === '/proposals/8') return b
      if (path === '/medicines' || path === '/facilities') return []
      return undefined
    })
    renderAt('/redistribution', <Redistribution />, '/redistribution')
    const list = await screen.findByRole('list', { name: 'Proposal list' })
    const items = within(list).getAllByRole('button')
    expect(items).toHaveLength(2)
    expect(within(items[0]).getByText('CRITICAL')).toBeInTheDocument()
    // C4: 'Priority 4,266' (whole number, with the ranking explained on hover) and plural units.
    expect(within(items[1]).getByText('4,266')).toBeInTheDocument()
    expect(within(items[1]).getByText(/Priority/)).toHaveAttribute('title', expect.stringMatching(/shortage covered/))
    expect(within(items[1]).getByText('120 capsules')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'How priority is ranked' })).toHaveAccessibleDescription(/waste avoided/)
    expect(calls.find((c) => c.url.startsWith('/api/v1/proposals?'))?.url).toContain('status=PROPOSED')
    await userEvent.click(items[0])
    await waitFor(() => expect(screen.getByTestId('loc').textContent).toBe('?proposal=8'))
    expect(await screen.findByTestId('map')).toHaveTextContent('1 arc')
    expect(screen.getByRole('button', { name: /Approve/ })).toBeInTheDocument()
  })
})

describe('Transfers board page', () => {
  it('shows the kanban columns and confirms receipt with the edited quantity', async () => {
    const rows = [
      proposal({ id: 11, status: 'APPROVED', allowed_actions: ['dispatch'] }),
      proposal({ id: 12, status: 'IN_TRANSIT', allowed_actions: ['receive'], eta_sim_date: '2026-12-10' }),
      proposal({ id: 13, status: 'RECEIVED', received_qty: 120 }),
      proposal({ id: 14, status: 'REJECTED', reason: 'no' }),
    ]
    const calls = mockApi((path, method) => {
      if (path === '/transfers') return rows
      if (path === '/proposals') return [proposal({ id: 20 })]
      if (path === '/transfers/12/receive' && method === 'POST') return { ...rows[1], status: 'RECEIVED' }
      return undefined
    })
    renderAt('/transfers', <Transfers />, '/transfers')
    const approved = await screen.findByRole('region', { name: /^Approved/ })
    expect(within(approved).getByRole('button', { name: /Dispatch/ })).toBeInTheDocument()
    expect(screen.getByText('1 proposal awaiting approval')).toBeInTheDocument()
    expect(screen.getByText('Rejected, expired and superseded')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Receive/ }))
    const dialog = await screen.findByRole('dialog')
    const input = within(dialog).getByRole('spinbutton')
    expect(input).toHaveValue(120)
    await userEvent.clear(input)
    await userEvent.type(input, '100')
    expect(within(dialog).getByText(/will be flagged/)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: /Receive/ }))
    await waitFor(() => expect(calls.some((c) => c.url === '/api/v1/transfers/12/receive')).toBe(true))
    expect(calls.find((c) => c.url === '/api/v1/transfers/12/receive')?.body).toEqual({ received_qty: 100 })
  })
})

describe('Procurement Planner page', () => {
  it('uses the default budget from settings and creates a PO from the selection', async () => {
    const item = (id: number, budget_ok: boolean) => ({
      id,
      facility: fac(1, 'A'),
      medicine: med,
      qty: 500,
      packs: 50,
      reorder_point: 300,
      max_level: 900,
      safety_stock: 100,
      projected_position: 200,
      mean_daily: 20,
      lead_time_days: 7,
      value_inr: 5000,
      priority: 1,
      abc_class: 'A',
      risk_level: 'CRITICAL',
      transfer_covered_qty: id === 1 ? 120 : 0,
      budget_ok,
      status: 'SUGGESTED',
    })
    const po = {
      id: 3,
      po_number: 'PO-0003',
      status: 'DRAFT',
      created_sim_date: '2026-12-09',
      created_by_name: 'Officer',
      budget_inr: 250000,
      total_inr: 5000,
      lines: [{ facility: fac(1, 'A'), medicine: med, qty: 500, packs: 50, value_inr: 5000 }],
      pdf_url: '/api/v1/procurement/po/3.pdf',
    }
    const calls = mockApi((path, method) => {
      if (path === '/settings')
        return { params: { default_budget_inr: 250000 }, defaults: { default_budget_inr: 250000 } }
      if (path === '/facilities') return []
      if (path === '/procurement/suggestions')
        return {
          budget_inr: 250000,
          total_required_inr: 10000,
          funded_inr: 5000,
          unfunded_inr: 5000,
          items: [item(1, true), item(2, false)],
        }
      if (path === '/procurement/pos') return []
      if (path === '/procurement/po' && method === 'POST') return po
      return undefined
    })
    renderAt('/procurement', <Procurement />, '/procurement')
    expect(await screen.findByText('Transfers already cover 120 units')).toBeInTheDocument()
    expect(calls.find((c) => c.url.startsWith('/api/v1/procurement/suggestions'))?.url).toContain('budget_inr=250000')
    await userEvent.click(screen.getByRole('button', { name: 'Select funded' }))
    expect(screen.getByText('1 selected')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Create PO/ }))
    await waitFor(() => expect(calls.some((c) => c.url === '/api/v1/procurement/po')).toBe(true))
    expect(calls.find((c) => c.url === '/api/v1/procurement/po')?.body).toEqual({
      suggestion_ids: [1],
      budget_inr: 250000,
    })
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Purchase order PO-0003')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /Download PDF/ })).toBeInTheDocument()
  })
})
