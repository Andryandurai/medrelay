// Trip plan (GET /routing/plan): role gate without a request, savings vs the stated baseline, the proven-optimal
// badge, van rows, the ordered stop list, planning mode (include_proposed=true), map geometry (numbered stops,
// zero-length legs skipped) and the Transfers page tab. Fixture: trimmed real response after approving the three
// Scenario 0 proposals on the seed. The Leaflet map is mocked (it does not run in jsdom).
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { MedicineRef, RoutingPlanOut, User } from '@/api/types'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import Transfers from '@/pages/Transfers'
import { TripPlan } from './TripPlan'
import { tripGeometry } from './TripMap'

vi.mock('@/components/NetworkMap', () => ({
  default: ({
    arcs,
    facilities,
    className,
  }: {
    arcs?: unknown[]
    facilities?: { label?: string | null }[]
    className?: string
  }) => (
    <div data-testid="map" className={className}>
      {arcs?.length ?? 0} legs; labels {(facilities ?? []).map((f) => f.label ?? '-').join(',')}
    </div>
  ),
}))

const F = {
  DH01: { id: 2, code: 'DH-01', name: 'Jasmine Hill District HQ Hospital', label: 'A', lat: 11.15, lon: 79.02 },
  PHC01: { id: 6, code: 'PHC-01', name: 'Lotus Pond Primary Health Centre', label: 'C', lat: 11.06, lon: 79.12 },
  CHC01: { id: 3, code: 'CHC-01', name: 'Kingfisher Bend Community Health Centre', label: 'B', lat: 11.25, lon: 79.1 },
  WH01: { id: 1, code: 'WH-01', name: 'Kaveri Valley District Drug Warehouse', label: null, lat: 11.12, lon: 78.975 },
}
const medY = {
  id: 9,
  code: 'MET500',
  name: 'Metformin 500 mg',
  display_name: 'Medicine Y · Metformin 500 mg',
  label: 'Y',
  ved_class: 'E' as const,
  cold_chain: false,
  unit: 'tablet',
}
const medZ = {
  id: 10,
  code: 'AML5',
  name: 'Amlodipine 5 mg',
  display_name: 'Medicine Z · Amlodipine 5 mg',
  label: 'Z',
  ved_class: 'E' as const,
  cold_chain: false,
  unit: 'tablet',
}
const medX = {
  id: 3,
  code: 'AMX500',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'capsule',
}
const line = (transfer_id: number, medicine: MedicineRef, qty: number, status = 'APPROVED') => ({
  transfer_id,
  medicine,
  qty,
  cold_chain: false,
  status,
})
const baselineMethod =
  'one dedicated round trip per served transfer: base -> pickup -> delivery -> base, cheapest compatible vehicle, same cost model'

const approvedPlan: RoutingPlanOut = {
  sim_date: '2026-12-09',
  include_proposed: false,
  transfers_considered: 3,
  vehicles: [
    {
      vehicle: { id: 4, code: 'VAN-02', cold_chain: false, capacity_units: 6000, base: F.DH01 },
      stops: [
        {
          seq: 1,
          facility: F.DH01,
          action: 'PICKUP',
          transfer_ids: [16],
          medicines: [line(16, medY, 37)],
          arrive_minute: 0,
          load_after: 37,
        },
        {
          seq: 2,
          facility: F.PHC01,
          action: 'PICKUP',
          transfer_ids: [18],
          medicines: [line(18, medZ, 18)],
          arrive_minute: 53.5,
          load_after: 55,
        },
        {
          seq: 3,
          facility: F.CHC01,
          action: 'DELIVERY',
          transfer_ids: [16, 18],
          medicines: [line(16, medY, 37), line(18, medZ, 18)],
          arrive_minute: 123.7,
          load_after: 0,
        },
        {
          seq: 4,
          facility: F.CHC01,
          action: 'PICKUP',
          transfer_ids: [4],
          medicines: [line(4, medX, 16)],
          arrive_minute: 123.7,
          load_after: 16,
        },
        {
          seq: 5,
          facility: F.DH01,
          action: 'DELIVERY',
          transfer_ids: [4],
          medicines: [line(4, medX, 16)],
          arrive_minute: 175.5,
          load_after: 0,
        },
      ],
      transfers: 3,
      distance_km: 65.2,
      duration_min: 190.5,
      cost_inr: 1473.6,
      max_load: 55,
      utilisation_pct: 0.9,
      shift_used_pct: 39.7,
    },
  ],
  idle_vehicles: [
    { id: 1, code: 'VAN-CC-01', cold_chain: true, capacity_units: 3000, base: F.WH01 },
    { id: 3, code: 'VAN-01', cold_chain: false, capacity_units: 8000, base: F.WH01 },
  ],
  unassigned: [],
  totals: { vehicles_used: 1, transfers: 3, distance_km: 65.2, duration_min: 190.5, cost_inr: 1473.6 },
  baseline: {
    trips: 3,
    distance_km: 138.8,
    duration_min: 367.7,
    cost_inr: 3398.44,
    served_only_by_bundling: 0,
    method: baselineMethod,
  },
  savings: { km: 73.6, km_pct: 53.0, minutes: 177.2, inr: 1924.84, inr_pct: 56.6, trips: 2 },
  solver: {
    status: 'SUCCESS',
    method: 'cheapest-insertion + relocate heuristic',
    ms: 0.6,
    total_ms: 6.6,
    ortools_cost_inr: 1473.6,
    heuristic_cost_inr: 1473.6,
    exact_cost_inr: 1473.6,
    proved_optimal: true,
    plan_cost_inr: 1473.6,
  },
  cost_model: { fixed_inr: 300.05, per_km_inr: 17.9992, r2: 1.0, fitted_on_routes: 156, method: 'least squares' },
  params: {
    service_min: 15,
    shift_min: 480,
    max_cold_chain_min: 240,
    time_limit_s: 5,
    metaheuristic: 'GREEDY_DESCENT',
  },
}

const planningPlan: RoutingPlanOut = {
  ...approvedPlan,
  include_proposed: true,
  transfers_considered: 4,
  vehicles: [
    {
      ...approvedPlan.vehicles[0],
      vehicle: { id: 1, code: 'VAN-CC-01', cold_chain: true, capacity_units: 3000, base: F.WH01 },
    },
  ],
  idle_vehicles: [],
  unassigned: [
    {
      transfer_id: 30,
      reason_key: 'FLEET_FULL',
      reason: "No vehicle time or capacity left in today's shifts.",
      status: 'PROPOSED',
      qty: 12,
      medicine: medX,
      from_facility: F.PHC01,
      to_facility: F.DH01,
    },
  ],
  solver: {
    ...approvedPlan.solver,
    proved_optimal: null as unknown as boolean,
    status: 'PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED',
  },
}

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Admin',
  title: '',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: [],
}

function mockPlan() {
  const urls: string[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = new URL(String(input), 'http://localhost')
    urls.push(url.pathname + url.search)
    if (url.pathname.endsWith('/routing/plan'))
      return new Response(
        JSON.stringify(url.searchParams.get('include_proposed') === 'true' ? planningPlan : approvedPlan),
        { status: 200 },
      )
    if (url.pathname.endsWith('/transfers') || url.pathname.endsWith('/proposals'))
      return new Response('[]', { status: 200 })
    return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 })
  })
  return urls
}

function LocationProbe() {
  return <output data-testid="loc">{useLocation().search}</output>
}

function wrap(ui: React.ReactNode, path = '/') {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                {ui}
                <LocationProbe />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

beforeEach(() => useAuth.setState({ token: 'tok', user: admin }))
afterEach(() => vi.restoreAllMocks())

describe('TripPlan', () => {
  it('shows a friendly note and makes no request for roles without access', () => {
    useAuth.setState({ token: 'tok', user: { ...admin, role: 'PHARMACIST', scope: 'FACILITY', facility_id: 2 } })
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    wrap(<TripPlan />)
    expect(screen.getByText('Trip planning is for logistics roles')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows savings against the stated baseline, the proven-optimal badge, vans and the ordered stops', async () => {
    const urls = mockPlan()
    wrap(<TripPlan />)
    expect(await screen.findByText('Proven optimal')).toBeInTheDocument()
    expect(urls[0]).toBe('/api/v1/routing/plan?include_proposed=false')
    expect(screen.getByText('saves ₹1,925 (56.6%)')).toBeInTheDocument()
    expect(screen.getByText('saves 74 km (53%)')).toBeInTheDocument()
    expect(screen.getByText('1 van vs 3 direct trips')).toBeInTheDocument()
    expect(screen.getByText(baselineMethod)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /VAN-02/, pressed: true })).toBeInTheDocument()
    expect(screen.getByText('VAN-CC-01')).toBeInTheDocument() // idle
    const stops = within(screen.getByRole('list', { name: 'Ordered stops of VAN-02' })).getAllByRole('listitem', {
      name: '',
    })
    expect(stops.length).toBeGreaterThanOrEqual(7) // leave base + 5 stops + back at base
    expect(screen.getAllByText('Pick up')).toHaveLength(3)
    expect(screen.getAllByText('Deliver')).toHaveLength(2)
    expect(screen.getByText('54 min into the shift · load after: 55')).toBeInTheDocument()
    expect(await screen.findByTestId('map')).toHaveTextContent('3 legs; labels 1·5,2,3·4')
  })

  it('planning mode asks for proposals too and shows the time-cap note, unassigned reasons and cold-chain styling', async () => {
    const urls = mockPlan()
    wrap(<TripPlan />)
    await screen.findByText('Proven optimal')
    await userEvent.click(screen.getByRole('switch', { name: /Include proposals/ }))
    expect(await screen.findByText('Time cap reached: best plan found in 5 s')).toBeInTheDocument()
    expect(urls).toContain('/api/v1/routing/plan?include_proposed=true')
    expect(screen.queryByText('Proven optimal')).toBeNull()
    expect(screen.getByText('Best plan found (no optimality bound)')).toBeInTheDocument()
    expect(screen.getByText('Fleet full')).toBeInTheDocument()
    expect(screen.getAllByText('Cold-chain van').length).toBeGreaterThan(0)
    await waitFor(() => expect(screen.getByTestId('map').className).toContain('mr-trip-map--cold'))
  })

  it("an empty world offers one click to plan with today's proposals", async () => {
    const urls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url.pathname + url.search)
      const empty = { ...approvedPlan, transfers_considered: 0, vehicles: [], unassigned: [] }
      return new Response(JSON.stringify(url.searchParams.get('include_proposed') === 'true' ? planningPlan : empty), {
        status: 200,
      })
    })
    wrap(<TripPlan />)
    expect(await screen.findByText('No approved transfers to plan')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Plan with today’s proposals' }))
    expect(await screen.findByText('Time cap reached: best plan found in 5 s')).toBeInTheDocument()
    expect(urls).toContain('/api/v1/routing/plan?include_proposed=true')
    expect(screen.getByRole('switch', { name: /Include proposals/ })).toHaveAttribute('aria-checked', 'true')
  })
})

describe('tripGeometry', () => {
  it('numbers every stop facility and skips zero-length legs', () => {
    const g = tripGeometry(approvedPlan.vehicles[0])
    expect(g.facilities.map((f) => [f.id, f.label])).toEqual([
      [2, '1·5'],
      [6, '2'],
      [3, '3·4'],
    ])
    // base DH-01 -> 1 (same) -> PHC-01 -> CHC-01 -> CHC-01 (same) -> DH-01 -> base (same): 3 legs
    expect(g.arcs).toHaveLength(3)
    expect(g.facilities.every((f) => f.worst_level === null)).toBe(true)
  })
})

describe('Transfers page views', () => {
  it('keeps the board as the default view and opens the trip plan tab (?view=plan)', async () => {
    mockPlan()
    wrap(<Transfers />, '/transfers')
    const tabs = await screen.findByRole('tablist', { name: 'Transfer views' })
    expect(within(tabs).getByRole('tab', { name: /Board/ })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(within(tabs).getByRole('tab', { name: 'Trip plan' }))
    expect(await screen.findByText('Proven optimal')).toBeInTheDocument()
    expect(screen.getByTestId('loc').textContent).toBe('?view=plan')
  })
})
