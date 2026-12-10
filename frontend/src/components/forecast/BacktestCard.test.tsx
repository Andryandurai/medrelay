import { configure, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { BacktestOut } from '@/api/types'
import { BacktestCard, backtestViewerHref } from './BacktestCard'

// Load-tolerant timings: the full suite runs many files in parallel next to other jobs (pages render slower).
vi.setConfig({ testTimeout: 20_000 })
configure({ asyncUtilTimeout: 8_000 })

function backtest(p: number): BacktestOut {
  return {
    facility: { id: 2, code: 'DH-01', name: 'Facility A', label: 'A' },
    medicine: {
      id: 3,
      code: 'AMX500',
      name: 'Amoxicillin 500 mg',
      display_name: 'Medicine X · Amoxicillin 500 mg',
      label: 'X',
      ved_class: 'V',
      cold_chain: false,
      unit: 'capsule',
    },
    run_id: 'r1',
    demand_class: 'SMOOTH',
    selected_model: 'ets',
    selected_model_name: 'Holt-Winters weekly',
    metrics: {
      pinball_p10: 0.1002,
      pinball_p50: 0.2376,
      pinball_p90: 0.1248,
      pinball_mean: 0.1542,
      scaled_pinball: 0.3006,
      crps: 0.3882,
      coverage_p10: 0.125,
      coverage_p50: 0.6071,
      coverage_p90: 0.875,
      mase: 0.9265,
      wape: 0.3971,
      fva_pct: 18.92,
      naive_pinball: 0.1901,
    },
    before_calibration: { pinball_mean: 0.1548, coverage_p10: 0.125, coverage_p90: 0.8571 },
    mid_coverage: { p10: 0.125, p50: 0.6071, p90: 0.875 },
    best_unconstrained: 'tsb',
    dm_vs_naive: { stat: 1.013, p_value: p },
    nested_scaled_pinball: { class_gated: 0.2847 },
    band_offsets: { base_p10: -0.591, base_p90: 0.902, conformal_p10: -0.007, conformal_p90: 0.072 },
    candidates: [
      {
        model: 'ets',
        name: 'Holt-Winters weekly',
        eligible: true,
        selected: true,
        rank: 3,
        pinball_mean: 0.1542,
        crps: 0.3882,
        mase: 0.93,
        coverage_p10: 0.125,
        coverage_p90: 0.875,
      },
      {
        model: 'tsb',
        name: 'TSB',
        eligible: false,
        selected: false,
        rank: 1,
        pinball_mean: 0.1432,
        crps: 0.36,
        mase: 0.85,
        coverage_p10: 0.1,
        coverage_p90: 0.821,
      },
      {
        model: 'ma',
        name: 'Moving average 28d',
        eligible: true,
        selected: false,
        rank: 2,
        pinball_mean: 0.15,
        crps: 0.37,
        mase: 0.87,
        coverage_p10: 0.07,
        coverage_p90: 0.875,
      },
    ],
    folds: [],
    horizon_days: 14,
    n_points: 56,
    calibration_class: 'SMOOTH',
  }
}

function mockApi(body: unknown, status = 200) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    if (String(input).includes('/models/backtest/2/3')) return new Response(JSON.stringify(body), { status })
    return new Response('[]', { status: 200 })
  })
}

function renderCard() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>
        <BacktestCard facilityId={2} medicineId={3} />
      </MemoryRouter>
    </Providers>,
  )
}

describe('BacktestCard', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows the selected model, calibrated metrics, an indicative DM badge, the scoreboard and the viewer link', async () => {
    mockApi(backtest(0.1577))
    renderCard()
    expect(await screen.findByText('Not significantly better than seasonal naive (p = 0.158)')).toBeInTheDocument()
    expect(screen.getByText(/Indicative only: 56 overlapping backtest days/)).toBeInTheDocument()
    expect(screen.getByText('0.155 → 0.154')).toBeInTheDocument() // mean pinball before → after calibration
    expect(screen.getByText('85.7% → 87.5%')).toBeInTheDocument() // P90 coverage before → after
    expect(screen.getByText('+18.9%')).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Candidates scored on the same folds' })
    const rows = within(table).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('TSB') // sorted by rank
    expect(within(table).getByRole('img', { name: 'Not allowed for SMOOTH demand' })).toBeInTheDocument()
    expect(within(table).getByText('Selected').closest('tr')).toHaveTextContent('Holt-Winters weekly')
    expect(screen.getByText(/Best on these folds: TSB, which is not allowed for SMOOTH demand/)).toBeInTheDocument()
    expect(screen.getByText(/does not beat the simple class rule/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open the backtest viewer/ })).toHaveAttribute(
      'href',
      backtestViewerHref(2, 3),
    )
    expect(backtestViewerHref(2, 3)).toBe('/models?facility_id=2&medicine_id=3#backtest')
    expect(document.querySelector('[data-tour="tour-forecast-backtest"]')).not.toBeNull()
  })

  it('says "better than seasonal naive" only when p < 0.05, and shows a calm empty state on 404', async () => {
    mockApi(backtest(0.012))
    const { unmount } = renderCard()
    expect(await screen.findByText('Better than seasonal naive (Diebold–Mariano p = 0.012)')).toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()
    mockApi({ detail: 'no row' }, 404)
    renderCard()
    expect(await screen.findByText('No backtest for this series in the latest engine run.')).toBeInTheDocument()
  })
})
