import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { WhatIfOut, WhatIfState } from '@/api/types'
import { niceStep, signedPts, WhatIfPanel } from './WhatIfPanel'

// Load-tolerant timings: the full suite runs many files in parallel next to other jobs (pages render slower).
vi.setConfig({ testTimeout: 20_000 })
configure({ asyncUtilTimeout: 8_000 })

const facA = { id: 2, code: 'DH-01', name: 'Facility A', label: 'A' }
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

function state(over: Partial<WhatIfState>): WhatIfState {
  return {
    on_hand: 5,
    incoming_qty: 60,
    daily_p50: 1.2111,
    days_of_cover: 4.13,
    lead_time_days: 7,
    p_stockout_7d: 0.864,
    p_stockout_14d: 0.999,
    p_stockout_30d: 1,
    days_p10: 2,
    days_p50: 4,
    days_p90: 7,
    stockout_date_p50: '2026-12-13',
    level: 'CRITICAL',
    sort_score: 11.863,
    projected_stock: [
      { date: '2026-12-09', p10: 2, p50: 4, p90: 5 },
      { date: '2026-12-10', p10: 1, p50: 3, p90: 4 },
    ],
    ...over,
  }
}

function response(url: URL): WhatIfOut {
  const m = Number(url.searchParams.get('demand_mult') ?? 1)
  const add = Number(url.searchParams.get('on_hand_delta') ?? 0)
  const baseline = state({})
  let scenario = state({})
  if (m === 1.5) scenario = state({ daily_p50: 1.8167, p_stockout_7d: 0.963, p_stockout_14d: 1, days_p50: 3 })
  if (add === 19)
    scenario = state({
      on_hand: 24,
      p_stockout_7d: 0.01,
      p_stockout_14d: 0.05,
      p_stockout_30d: 0.3,
      days_p50: null,
      days_p90: null,
      level: 'MEDIUM',
    })
  return {
    label: 'What-if on simulated data (stock planning support, not a prediction and not clinical advice)',
    run_id: 'r1',
    sim_date: '2026-12-09',
    facility: facA,
    medicine: medX,
    inputs: {
      demand_mult: m,
      lead_time_days: 7,
      baseline_lead_time_days: 7,
      on_hand_delta: add,
      incoming_delta: 0,
      incoming_delta_date: null,
      paths: 1000,
      horizon_days: 60,
    },
    baseline,
    scenario,
    delta: {},
    units_for_target: {
      target: 'P(stockout within 14 days) <= 0.05',
      baseline_extra_units: 19,
      scenario_extra_units: add === 19 ? 0 : 19,
    },
    stored: { level: 'CRITICAL', p_stockout_14d: 0.999 },
    method: 'Risk-engine Monte Carlo re-run for one series.',
  }
}

const calls: string[] = []
function mockApi() {
  calls.length = 0
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname.endsWith('/whatif/risk')) {
      calls.push(url.search)
      return new Response(JSON.stringify(response(url)), { status: 200 })
    }
    return new Response('[]', { status: 200 })
  })
}

function renderPanel() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>
        <WhatIfPanel facilityId={2} medicineId={3} unit="capsule" />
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

describe('WhatIfPanel', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows baseline vs scenario from the API and re-queries (debounced) when demand moves', async () => {
    mockApi()
    renderPanel()
    expect(document.querySelector('[data-tour="tour-whatif"]')).not.toBeNull()
    const table = await screen.findByRole('table', { name: 'What if…?' })
    expect(within(table).getByRole('columnheader', { name: 'Today (baseline)' })).toBeInTheDocument()
    expect(within(table).getByRole('columnheader', { name: 'Scenario' })).toBeInTheDocument()
    expect(within(table).getAllByText('86.4%')).toHaveLength(2)
    expect(screen.getByText(/Target:/)).toHaveTextContent('P(stockout within 14 days) <= 0.05')
    // Reset is disabled while every input is at its baseline value.
    expect(screen.getByRole('button', { name: 'Reset' })).toBeDisabled()

    fireEvent.change(screen.getByRole('slider', { name: 'Demand multiplier' }), { target: { value: '1.5' } })
    expect(await screen.findByText('96.3%', undefined, { timeout: 8000 })).toBeInTheDocument()
    expect(calls.some((c) => c.includes('demand_mult=1.5'))).toBe(true)
    // Only the settled value was requested (the debounce skips nothing in between here, but never sends lead time).
    expect(calls.every((c) => !c.includes('lead_time_days'))).toBe(true)
    expect(screen.getByRole('button', { name: 'Reset' })).toBeEnabled()
    expect(screen.getByText(/level CRITICAL → CRITICAL/)).toBeInTheDocument()
  })

  it('offers the engine’s “units for target” as a one-click scenario and labels the result honestly', async () => {
    mockApi()
    renderPanel()
    const tryBtn = await screen.findByRole('button', { name: 'Try: add 19 units today' })
    fireEvent.click(tryBtn)
    await waitFor(() => expect(calls.some((c) => c.includes('on_hand_delta=19'))).toBe(true), { timeout: 8000 })
    expect(await screen.findByText(/level CRITICAL → MEDIUM/, undefined, { timeout: 8000 })).toBeInTheDocument()
    // Days to stock-out beyond the horizon read as "none in 60 d", not as a number.
    expect(screen.getAllByText('none in 60 d').length).toBeGreaterThan(0)
    expect(screen.getByText(/not a prediction and not clinical advice/)).toBeInTheDocument()
    expect(screen.getByText('Method notes')).toBeInTheDocument()
  })

  it('helpers: niceStep and signedPts', () => {
    expect(niceStep(1.2)).toBe(5)
    expect(niceStep(0.1)).toBe(1)
    expect(niceStep(40)).toBe(200)
    expect(signedPts(0.053)).toBe('+5.3')
    expect(signedPts(-0.0821)).toBe('−8.2')
    expect(signedPts(0)).toBe('0')
    expect(signedPts(null)).toBeNull()
  })
})
