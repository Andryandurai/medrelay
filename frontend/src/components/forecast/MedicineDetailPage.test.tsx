import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { FacilityDetail, ForecastOut, InventoryRow, RiskRow } from '@/api/types'
import FacilityPage from '@/pages/Facility'
import MedicineDetail from '@/pages/MedicineDetail'

const facA = { id: 1, code: 'FA', name: 'Facility A', label: 'A' }
const medX = {
  id: 7,
  code: 'MX',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'tablet',
}
const risk: RiskRow = {
  id: 11,
  run_id: 'r1',
  facility: facA,
  medicine: medX,
  on_hand: 40,
  incoming_qty: 100,
  daily_p50: 10,
  days_of_cover: 4,
  lead_time_days: 7,
  p_stockout_7d: 0.9,
  p_stockout_14d: 0.95,
  p_stockout_30d: 0.99,
  days_p10: 3,
  days_p50: 4,
  days_p90: 6,
  stockout_date_p50: '2026-12-13',
  level: 'CRITICAL',
  sort_score: 1,
}
const forecast: ForecastOut = {
  facility: facA,
  medicine: medX,
  run_id: 'r1',
  sim_date: '2026-12-09',
  history: [
    { date: '2026-12-07', qty_issued: 0, demand_recorded: 8, stockout: true },
    { date: '2026-12-08', qty_issued: 12, demand_recorded: 12, stockout: false },
  ],
  forecast: [
    { date: '2026-12-10', p10: 8, p50: 10, p90: 14 },
    { date: '2026-12-11', p10: 9, p50: 11, p90: 15 },
  ],
  projected_stock: [
    { date: '2026-12-10', p10: 20, p50: 30, p90: 34 },
    { date: '2026-12-11', p10: 0, p50: 19, p90: 25 },
  ],
  incoming: [{ date: '2026-12-11', qty: 100, source: 'PO' }],
  risk,
  model: {
    name: 'Croston-SBA',
    demand_class: 'intermittent',
    adi: 1.4,
    cv2: 0.3,
    mase: 0.82,
    wape: 0.31,
    p90_coverage: 0.88,
    beats_naive: true,
    trend_pct: 38,
    seasonal_factor: 1.12,
    low_confidence: false,
  },
  batches: [
    {
      id: 5,
      lot_no: 'LOT-X-01',
      expiry_date: '2027-01-20',
      qty_on_hand: 40,
      days_to_expiry: 42,
      expected_consumed_before_expiry: 40,
      units_at_risk: 0,
      action: 'USE_FIRST',
    },
  ],
}
const inventory: InventoryRow[] = [
  {
    facility: facA,
    medicine: medX,
    on_hand: 40,
    batches: [{ id: 5, lot_no: 'LOT-X-01', expiry_date: '2027-01-20', qty_on_hand: 40, days_to_expiry: 42 }],
    daily_p50: 10,
    days_of_cover: 4,
    lead_time_days: 7,
    risk_level: 'CRITICAL',
    idle: false,
  },
]
const facility: FacilityDetail = {
  ...facA,
  type: 'DISTRICT_HOSPITAL',
  block: 'North',
  lat: 11,
  lon: 78,
  has_cold_chain: true,
  fridge_online: true,
  last_data_update: '2026-12-09',
  freshness_days: 0,
  freshness: 'OK',
  risk_counts: { CRITICAL: 1, HIGH: 0, MEDIUM: 2, LOW: 5 },
  worst_level: 'CRITICAL',
  value_at_risk_inr: 125000,
  inventory,
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })

function mockApi() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    if (url.includes('/forecasts/1/7')) return json(forecast)
    if (url.includes('/risks')) return json([risk])
    if (url.includes('/inventory')) return json(inventory)
    if (url.includes('/facilities/1')) return json(facility)
    if (url.includes('/sim/state'))
      return json({
        current_sim_date: '2026-12-09',
        seed: 1,
        scenario0_loaded: true,
        active_scenarios: ['fever_outbreak'],
        latest_run_id: 'r1',
        demo_mode: true,
        llm_enabled: false,
        scenarios: [{ key: 'fever_outbreak', name: 'Fever outbreak', description: '', active: true }],
      })
    if (url.includes('/explanations/'))
      return json({
        subject_type: 'risk',
        subject_id: 11,
        run_id: 'r1',
        lang: 'en',
        text: 'Stock covers 4 days.',
        method: 'TEMPLATE',
        headline: 'Facility A may run out of Medicine X',
        drivers: [],
        affected_facilities: [],
        recommended_actions: [],
        facts: {},
      })
    return json([])
  })
}

function renderAt(path: string) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/medicine/:facilityId/:medicineId" element={<MedicineDetail />} />
          <Route path="/facilities/:id" element={<FacilityPage />} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

beforeAll(() => {
  // Recharts' ResponsiveContainer needs ResizeObserver, which jsdom lacks.
  if (!('ResizeObserver' in globalThis)) {
    class RO {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', RO)
  }
})

describe('Medicine detail and Facility pages', () => {
  afterEach(() => vi.restoreAllMocks())

  it('renders header stats, an aria chart summary, Why panel, model card and FEFO batches', async () => {
    mockApi()
    renderAt('/medicine/1/7')
    expect(await screen.findByText('3–6 days')).toBeInTheDocument()
    expect(screen.getAllByText('CRITICAL').length).toBeGreaterThan(0)
    const fig = screen.getByRole('figure', { name: /Projected stock reaches zero around 13 Dec 2026/ })
    expect(fig).toHaveAccessibleName(expect.stringContaining('1 stockout days'))
    expect(await screen.findByText('Facility A may run out of Medicine X')).toBeInTheDocument()
    expect(screen.getByText('Croston-SBA')).toBeInTheDocument()
    expect(screen.getByText('0.82')).toBeInTheDocument()
    const batches = screen.getByRole('table', { name: 'Batches (FEFO projection)' })
    expect(within(batches).getByText('LOT-X-01')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /draft a purchase order/i })).toHaveAttribute(
      'href',
      '/procurement?facility_id=1',
    )
    // B9: the h1 shows the full name (E2E: contains 'Medicine X'); forecast and Why are guided-demo targets.
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Medicine X · Amoxicillin 500 mg')
    expect(document.querySelector('[data-tour="forecast"]')).not.toBeNull()
    expect(document.querySelector('[data-tour="why"]')).not.toBeNull()
    // B5: the demand panel opens on the last 6 weeks, with a pressed-state toggle.
    const range = screen.getByRole('group', { name: 'History shown' })
    expect(within(range).getByRole('button', { name: 'Last 6 weeks' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(range).getByRole('button', { name: 'All history' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('renders the facility header and an inventory table linking to medicine detail', async () => {
    mockApi()
    renderAt('/facilities/1')
    expect(await screen.findByText('District hospital')).toBeInTheDocument()
    expect(screen.getByText('Up to date')).toBeInTheDocument()
    expect(await screen.findByText('Fever outbreak')).toBeInTheDocument()
    const table = await screen.findByRole('table', { name: 'Inventory' })
    expect(within(table).getByText('Medicine X · Amoxicillin 500 mg')).toBeInTheDocument()
    expect(within(table).getByText('CRITICAL')).toBeInTheDocument()
    // B9: quantities carry their unit.
    expect(within(table).getByText('tablets')).toBeInTheDocument()
  })
})
