// See/predict pages: Trace entry points (risk header, forecast card, top-risk rows, expiry
// rows), the what-if and backtest panels (guided-tour targets) on medicine detail. Simulated fixtures only.
import type { ReactElement } from 'react'
import { configure, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { ExpiryOut, ForecastOut, RiskRow } from '@/api/types'
import { TopRisksTable } from '@/components/command/TopRisksTable'
import Expiry from '@/pages/Expiry'
import MedicineDetail from '@/pages/MedicineDetail'

// Load-tolerant timings: the full suite runs many files in parallel next to other jobs (pages render slower).
vi.setConfig({ testTimeout: 20_000 })
configure({ asyncUtilTimeout: 8_000 })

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
  history: [{ date: '2026-12-08', qty_issued: 12, demand_recorded: 12, stockout: false }],
  forecast: [{ date: '2026-12-10', p10: 8, p50: 10, p90: 14 }],
  projected_stock: [{ date: '2026-12-10', p10: 20, p50: 30, p90: 34 }],
  incoming: [],
  risk,
  model: null,
  batches: [],
}
const expiry: ExpiryOut = {
  horizon_days: 90,
  total_units_at_risk: 43,
  total_value_at_risk_inr: 95,
  value_at_risk_30d_inr: 95,
  items: [
    {
      id: 57,
      batch_id: 1787,
      lot_no: 'LX-9',
      facility: facA,
      medicine: medX,
      expiry_date: '2027-01-08',
      days_to_expiry: 30,
      qty_on_hand: 100,
      expected_consumed_before_expiry: 57,
      units_at_risk: 43,
      value_at_risk_inr: 95,
      action: 'TRANSFER',
      expiry_week: '2027-01-04',
    },
  ],
}

function mockApi() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200 })
    if (url.includes('/forecasts/1/7')) return json(forecast)
    if (url.includes('/risks')) return json([risk])
    if (url.includes('/expiry')) return json(expiry)
    // The trace itself is covered by components/trace tests; here a 404 keeps the drawer in its error state.
    if (url.includes('/trace/')) return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 })
    if (url.includes('/sim/state')) return json({ current_sim_date: '2026-12-09', scenarios: [], active_scenarios: [] })
    return json([])
  })
}

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>
}

function renderAt(path: string, el: ReactElement, route: string) {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

beforeAll(() => {
  if (!('ResizeObserver' in globalThis)) {
    class RO {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', RO)
  }
})

describe('see/predict trace entry points', () => {
  afterEach(() => vi.restoreAllMocks())

  it('medicine detail: Trace on the risk header and the forecast; what-if and backtest are tour targets', async () => {
    mockApi()
    renderAt('/medicine/1/7', <MedicineDetail />, '/medicine/:facilityId/:medicineId')
    const what = 'Facility A × Medicine X · Amoxicillin 500 mg'
    const traces = await screen.findAllByRole('button', { name: `Trace how this was computed: ${what}` })
    expect(traces).toHaveLength(2) // risk header + forecast card
    const forecastCard = document.querySelector('[data-tour="forecast"]') as HTMLElement
    expect(within(forecastCard).getByRole('button', { name: /Trace how this was computed/ })).toBeInTheDocument()
    expect(document.querySelector('[data-tour="tour-whatif"]')).not.toBeNull()
    expect(document.querySelector('[data-tour="tour-forecast-backtest"]')).not.toBeNull()
  })

  it('medicine detail of another facility (403): the what-if and backtest panels send no requests', async () => {
    const urls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      urls.push(url)
      if (url.includes('/forecasts/') || url.includes('/risks'))
        return new Response(JSON.stringify({ detail: 'Not allowed' }), { status: 403 })
      if (url.includes('/sim/state'))
        return new Response(JSON.stringify({ current_sim_date: '2026-12-09', scenarios: [], active_scenarios: [] }), {
          status: 200,
        })
      return new Response('[]', { status: 200 })
    })
    renderAt('/medicine/1/7', <MedicineDetail />, '/medicine/:facilityId/:medicineId')
    await vi.waitFor(() => expect(urls.some((u) => u.includes('/forecasts/1/7'))).toBe(true))
    await new Promise((r) => setTimeout(r, 300))
    expect(urls.filter((u) => u.includes('/whatif/') || u.includes('/models/backtest/'))).toEqual([])
    expect(document.querySelector('[data-tour="tour-whatif"]')).toBeNull()
  })

  it('top risks: an icon Trace button per row that does not open the row', async () => {
    mockApi()
    renderAt('/', <TopRisksTable limit={10} />, '/')
    const btn = await screen.findByRole('button', {
      name: 'Trace how this was computed: Facility A × Medicine X · Amoxicillin 500 mg',
    })
    await userEvent.click(btn)
    // The row click would navigate to /medicine/1/7; the trace click must not.
    expect(screen.queryByTestId('where')).toBeNull()
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('expiry radar: a Trace button on each row and on the selected row’s Why card', async () => {
    mockApi()
    renderAt('/expiry', <Expiry />, '/expiry')
    const table = await screen.findByRole('table', { name: 'At-risk batches' })
    const rowBtn = await within(table).findByRole('button', { name: /Trace how this was computed: Lot LX-9/ })
    expect(rowBtn).toBeInTheDocument()
    // The highest-value row is selected by default, so its Why card carries a labelled Trace button too.
    await waitFor(
      () => expect(screen.getAllByRole('button', { name: /Trace how this was computed: Lot LX-9/ })).toHaveLength(2),
      {
        timeout: 8000,
      },
    )
  })
})
