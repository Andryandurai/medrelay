import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { FacilitySummary, InventoryRow, Medicine, Proposal, User } from '@/api/types'
import { useAuth } from '@/stores/auth'
import CommandCentre from '@/pages/CommandCentre'

// Leaflet does not run in jsdom: replace the map with a stub that exposes markers as buttons.
vi.mock('@/components/NetworkMap', () => ({
  default: ({
    facilities,
    arcs,
    onSelect,
  }: {
    facilities: FacilitySummary[]
    arcs: unknown[]
    onSelect?: (id: number) => void
  }) => (
    <div data-testid="map">
      <span>{`${arcs.length} arcs`}</span>
      {facilities.map((f) => (
        <button key={f.id} type="button" onClick={() => onSelect?.(f.id)}>
          {`marker ${f.name}`}
        </button>
      ))}
    </div>
  ),
}))

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Admin',
  title: 'District Drug Officer',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['briefing:read', 'proposal:approve', 'proposal:approve_any', 'sim:control'],
}

const facA: FacilitySummary = {
  id: 1,
  code: 'FA',
  name: 'Facility A',
  label: 'A',
  type: 'DISTRICT_HOSPITAL',
  block: null,
  lat: 11,
  lon: 78,
  has_cold_chain: true,
  fridge_online: true,
  last_data_update: '2026-12-09',
  freshness_days: 0,
  freshness: 'OK',
  risk_counts: { CRITICAL: 1, HIGH: 0, MEDIUM: 0, LOW: 3 },
  worst_level: 'CRITICAL',
  value_at_risk_inr: 1000,
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })

const briefing = {
  sim_date: '2026-12-09',
  run_id: 'r1',
  lang: 'en',
  method: 'TEMPLATE',
  headline: 'Quiet day',
  items: [],
}

const simState = {
  current_sim_date: '2026-12-09',
  seed: 1,
  scenario0_loaded: true,
  active_scenarios: [],
  latest_run_id: 'r1',
  demo_mode: true,
  llm_enabled: false,
  scenarios: [],
}

const facB: FacilitySummary = {
  ...facA,
  id: 2,
  code: 'FB',
  name: 'Facility B',
  label: 'B',
  type: 'PHC',
  worst_level: 'LOW',
}
const medX: Medicine = {
  id: 7,
  code: 'MX',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V',
  cold_chain: false,
  unit: 'capsule',
  generic_name: 'Amoxicillin',
  strength: '500 mg',
  dosage_form: 'capsule',
  nlem_section: '6.2',
  level: 'P',
  abc_class: 'A',
  unit_cost_inr: 2,
  pack_size: 10,
  min_remaining_shelf_days: 30,
  therapeutic_group: 'Antibiotic',
}
const ref = (f: FacilitySummary) => ({ id: f.id, code: f.code, name: f.name, label: f.label })
const inv = (f: FacilitySummary, on_hand: number, level: InventoryRow['risk_level'], cover: number): InventoryRow => ({
  facility: ref(f),
  medicine: medX,
  on_hand,
  batches: [],
  daily_p50: 4,
  days_of_cover: cover,
  lead_time_days: 7,
  risk_level: level,
  idle: false,
})
const pBA = {
  id: 31,
  run_id: 'r1',
  medicine: medX,
  from_facility: { ...ref(facB), lat: 11.2, lon: 78.2 },
  to_facility: { ...ref(facA), lat: 11, lon: 78 },
  batch: null,
  qty: 16,
  packs: 2,
  status: 'PROPOSED',
  score: 5,
  value_inr: 32,
  waste_avoided_inr: 0,
  shortfall_covered_units: 16,
  distance_km: 18,
  travel_minutes: 35,
  constraint_checks: [],
  all_passed: true,
  solver: 'CP-SAT',
  source: 'ENGINE',
  receiver_level: 'CRITICAL',
  requires_admin: false,
  created_by_name: null,
  approved_by_name: null,
  reason: null,
  created_sim_date: '2026-12-09',
  approved_sim_date: null,
  dispatched_sim_date: null,
  eta_sim_date: null,
  received_sim_date: null,
  received_qty: null,
  mismatch: false,
  allowed_actions: ['approve', 'reject'],
} as Proposal

describe('CommandCentre page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows API KPIs, the briefing, the map with a facility drawer, and empty states', async () => {
    useAuth.setState({ token: 't', user: admin })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/dashboard/summary'))
        return json({
          sim_date: '2026-12-09',
          run_id: 'r1',
          kpis: {
            facilities_at_risk: 3,
            critical_medicines: 2,
            expiry_value_30d_inr: 123456,
            pending_approvals: 4,
            units_at_risk_30d: 50,
            in_transit: 1,
          },
          activity: [{ ts: '2026-12-09T10:00:00Z', sim_date: '2026-12-09', kind: 'ENGINE', text: 'Engine run OK' }],
        })
      if (url.includes('/sim/state'))
        return json({
          current_sim_date: '2026-12-09',
          seed: 1,
          scenario0_loaded: true,
          active_scenarios: [],
          latest_run_id: 'r1',
          demo_mode: true,
          llm_enabled: false,
          scenarios: [],
        })
      if (url.includes('/briefing'))
        return json({
          sim_date: '2026-12-09',
          run_id: 'r1',
          lang: 'en',
          method: 'TEMPLATE',
          headline: 'Two critical stockouts today',
          items: [
            {
              rank: 1,
              severity: 'CRITICAL',
              title: 'Facility A: Medicine X',
              text: 'About 4 days of cover left.',
              facility: null,
              medicine: null,
              action: { type: 'OPEN_PROPOSAL', id: '9', label: 'Review transfer B → A' },
            },
          ],
        })
      if (url.includes('/facilities')) return json([facA])
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(await screen.findByText('₹1.2 L')).toBeInTheDocument()
    expect(screen.getByText('Two critical stockouts today')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Review transfer B → A/ })).toBeInTheDocument()
    expect(await screen.findByText('Engine run OK')).toBeInTheDocument()
    expect(await screen.findByText('No proposals are waiting for approval.')).toBeInTheDocument()
    expect(await screen.findByText('No stockout risks right now.')).toBeInTheDocument()

    // The map is lazy-loaded: under a busy parallel run the chunk can take longer than the 1 s default.
    await userEvent.click(await screen.findByRole('button', { name: 'marker Facility A' }, { timeout: 5000 }))
    const drawer = await screen.findByRole('dialog')
    expect(within(drawer).getByText('District hospital')).toBeInTheDocument()
    expect(within(drawer).getByRole('link', { name: /open facility page/i })).toHaveAttribute('href', '/facilities/1')
  })

  it('gives a pharmacist their facility focus and their alerts instead of the briefing', async () => {
    useAuth.setState({
      token: 't',
      user: {
        ...admin,
        role: 'PHARMACIST',
        scope: 'FACILITY',
        facility_id: 1,
        facility_name: 'Facility A',
        facility_label: 'A',
        permissions: ['proposal:create', 'transfer:dispatch', 'transfer:receive'],
      },
    })
    const urls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      urls.push(url)
      if (url.includes('/alerts'))
        return json([
          {
            id: 5,
            type: 'RISK',
            severity: 'CRITICAL',
            facility: null,
            medicine: null,
            message: 'Medicine X is critical at Facility A',
            subject_type: null,
            subject_id: null,
            created_sim_date: '2026-12-09',
            read: false,
          },
        ])
      if (url.includes('/facilities')) return json([facA])
      if (url.includes('/sim/state')) return json(simState)
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(screen.getByRole('link', { name: /your facility focus/i })).toHaveAttribute('href', '/facilities/1')
    expect(await screen.findByText('Your alerts')).toBeInTheDocument()
    expect(await screen.findByText('Medicine X is critical at Facility A')).toBeInTheDocument()
    expect(screen.queryByText('AI briefing')).toBeNull()
    expect(urls.some((u) => u.includes('/briefing'))).toBe(false)
  })

  it('shows the Scenario 0 table from the API (cells link to medicine detail) and the engine response', async () => {
    useAuth.setState({ token: 't', user: admin })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = decodeURIComponent(String(input))
      if (url.includes('/sim/state')) return json(simState)
      if (url.includes('/briefing')) return json(briefing)
      if (url.includes('/medicines')) return json([medX])
      if (url.includes('/inventory?facility_id=1')) return json([inv(facA, 16, 'CRITICAL', 2.4)])
      if (url.includes('/inventory?facility_id=2')) return json([inv(facB, 300, 'LOW', 61.6)])
      if (url.includes('/proposals') && url.includes('RECEIVED')) return json([pBA])
      if (url.includes('/facilities')) return json([facA, facB])
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    const grid = await screen.findByRole('table', { name: /Stock on hand for Facilities A, B and C/ })
    const cellA = await within(grid).findByRole('link', { name: /Facility A × Medicine X/ })
    expect(cellA).toHaveAttribute('href', '/medicine/1/7')
    expect(within(cellA).getByText('16')).toBeInTheDocument()
    expect(within(cellA).getByText('capsules')).toBeInTheDocument()
    expect(within(cellA).getByText('CRITICAL')).toBeInTheDocument()
    const cellB = within(grid).getByRole('link', { name: /Facility B × Medicine X/ })
    expect(within(cellB).getByText('300')).toBeInTheDocument()
    expect(within(cellB).getByText('62 d cover')).toBeInTheDocument()
    // The engines' response: B -> A, linked to the Studio; still unplayed, so no 'played forward' note.
    const response = await screen.findByRole('link', { name: /B → A/ })
    expect(response).toHaveAttribute('href', '/redistribution?proposal=31&status=all')
    expect(within(response).getByText(/16 capsules/)).toBeInTheDocument()
    expect(screen.queryByText('This example has already been played forward.')).toBeNull()
    // The header jumps to the card; the Top risks table stays the page's first <table> (E2E).
    expect(screen.getByRole('link', { name: /Scenario 0/ })).toHaveAttribute('href', '#scenario0')
    expect(document.querySelector('#scenario0 table')).toBeNull()
  })

  it('tells Pharmacist B how many approved transfers to dispatch (count from the API)', async () => {
    useAuth.setState({
      token: 't',
      user: {
        ...admin,
        id: 5,
        email: 'pharmacist.b@medrelay.demo',
        role: 'PHARMACIST',
        scope: 'FACILITY',
        facility_id: 2,
        facility_name: 'Facility B',
        facility_label: 'B',
        permissions: ['proposal:create', 'transfer:dispatch', 'transfer:receive'],
      },
    })
    const toDispatch = (id: number) => ({ ...pBA, id, status: 'APPROVED', allowed_actions: ['dispatch', 'cancel'] })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = decodeURIComponent(String(input))
      if (url.includes('/transfers?status=APPROVED'))
        return json([toDispatch(31), toDispatch(32), { ...toDispatch(33), allowed_actions: [] }])
      if (url.includes('/facilities')) return json([facA, facB])
      if (url.includes('/sim/state')) return json(simState)
      return json([])
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(await screen.findByRole('heading', { name: '2 approved transfers to dispatch' })).toBeInTheDocument()
    expect(screen.getByText('16 capsules Medicine X · Amoxicillin 500 mg to A · Facility A.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Dispatch now/ })).toHaveAttribute('href', '/transfers')
    await userEvent.click(screen.getByRole('button', { name: 'Hide' }))
    expect(screen.queryByText('2 approved transfers to dispatch')).toBeNull()
    expect(sessionStorage.getItem('mr-next:pharmacist.b@medrelay.demo')).toBe('1')
    sessionStorage.clear()
  })

  it('shows the read-only next step to the auditor, and nothing new to the admin', async () => {
    useAuth.setState({
      token: 't',
      user: { ...admin, id: 6, email: 'auditor@medrelay.demo', role: 'AUDITOR', permissions: ['audit:read'] },
    })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/briefing')) return json(briefing)
      if (url.includes('/facilities')) return json([facA])
      if (url.includes('/sim/state')) return json(simState)
      return json([])
    })
    const view = render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    expect(await screen.findByRole('heading', { name: 'You are in read-only mode' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open audit log/ })).toHaveAttribute('href', '/audit')
    view.unmount()

    useAuth.setState({ token: 't', user: { ...admin, permissions: [...admin.permissions, 'audit:read'] } })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <CommandCentre />
        </MemoryRouter>
      </Providers>,
    )
    await screen.findByText('Network Pulse')
    expect(screen.queryByText('You are in read-only mode')).toBeNull()
  })
})
