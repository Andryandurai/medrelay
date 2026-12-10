// Models page: calibration chart with the tour id, the honest nested-selection note, the backtest
// viewer for Facility A x Medicine X (folds, DM badge, candidate scoreboard with the margin rule), the detector
// comparison (selected method + stored union + per-outbreak timeline) and outbreak details by method.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { BacktestOut, ModelsOut, SignalRow, SignalsEvalOut, User } from '@/api/types'
import Models from '@/pages/Models'
import { useAuth } from '@/stores/auth'

const officer: User = {
  id: 2,
  email: 'officer@medrelay.demo',
  name: 'Demo Officer',
  title: 'Officer',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: [],
}

const A = { id: 2, code: 'DH-01', name: 'Jasmine Hill District HQ Hospital', label: 'A' }
const W = { id: 1, code: 'WH-01', name: 'Kaveri Valley Warehouse', label: null }
const X = {
  id: 3,
  code: 'AMX500',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'capsule',
}
const P = {
  id: 1,
  code: 'PCM500',
  name: 'Paracetamol 500 mg',
  display_name: 'Paracetamol 500 mg',
  label: null,
  ved_class: 'D' as const,
  cold_chain: false,
  unit: 'tablet',
}

const cal = (b: number, a: number) => [
  { q: 0.1, nominal: 0.1, adjusted: true, observed_before: 0.4, observed_after: 0.4 },
  { q: 0.5, nominal: 0.5, adjusted: false, observed_before: 0.588, observed_after: 0.588 },
  { q: 0.9, nominal: 0.9, adjusted: true, observed_before: b, observed_after: a },
]

const metrics: ModelsOut = {
  run_id: 'R1',
  n_series: 2,
  share_beating_naive: 0.871,
  median_mase: 0.8885,
  mean_wape: 0.91,
  mean_p90_coverage: 0.9076,
  by_class: { SMOOTH: { n: 2, median_mase: 0.84, share_beating_naive: 1 } },
  series: [
    {
      facility: W,
      medicine: P,
      demand_class: 'SMOOTH',
      model: 'Holt-Winters weekly',
      mase: 0.93,
      wape: 0.13,
      p90_coverage: 0.91,
      beats_naive: true,
      pinball_mean: 3.6,
      crps: 8.7,
      fva_pct: 19.07,
    },
    {
      facility: A,
      medicine: X,
      demand_class: 'SMOOTH',
      model: 'Holt-Winters weekly',
      mase: 0.93,
      wape: 0.4,
      p90_coverage: 0.875,
      beats_naive: true,
      pinball_mean: 0.154,
      crps: 0.388,
      fva_pct: 18.92,
    },
  ],
  spike_eval: null,
  signals: [],
  mean_pinball: 0.3861,
  mean_pinball_before: 0.3867,
  mean_scaled_pinball: 0.2892,
  mean_crps: 0.9673,
  fva: { median: 21.46, share_positive: 0.9194, n: 248, share_significant: 0.5081, share_naive_significant: 0.0161 },
  model_selection: { 'Croston-SBA': 157, 'Holt-Winters weekly': 70 },
  selection_eval: {
    nested_scaled_pinball: {
      class_gated: 0.2931,
      class_gated_no_margin: 0.2938,
      unconstrained: 0.3064,
      class_rule_v1: 0.2932,
      seasonal_naive: 0.371,
    },
    share_unconstrained_best_differs: 0.64,
    n_series: 248,
  },
  calibration: {
    overall: cal(0.8895, 0.9076),
    by_class: { SMOOTH: cal(0.8835, 0.9005) },
    by_lead: [
      { lead: 1, p10: 0.385, p90: 0.913 },
      { lead: 2, p10: 0.394, p90: 0.897 },
    ],
  },
}

const fold = (origin: string) => ({
  origin,
  dates: ['2026-10-14', '2026-10-15', '2026-10-16'],
  actual: [2, 1, 3],
  p10: [0.6, 0.35, 0.96],
  p50: [1.05, 0.79, 1.5],
  p90: [2, 1.71, 2.6],
  naive: [1, 0, 1],
})

const backtest: BacktestOut = {
  facility: A,
  medicine: X,
  run_id: 'R1',
  demand_class: 'SMOOTH',
  selected_model: 'ets',
  selected_model_name: 'Holt-Winters weekly',
  metrics: {
    pinball_p10: 0.1,
    pinball_p50: 0.24,
    pinball_p90: 0.12,
    pinball_mean: 0.1542,
    scaled_pinball: 0.3,
    crps: 0.388,
    coverage_p10: 0.125,
    coverage_p50: 0.6,
    coverage_p90: 0.875,
    mase: 0.9265,
    wape: 0.397,
    fva_pct: 18.92,
    naive_pinball: 0.19,
  },
  before_calibration: { pinball_mean: 0.1548, coverage_p90: 0.857 },
  mid_coverage: { p10: 0.125, p50: 0.6, p90: 0.875 },
  best_unconstrained: 'tsb',
  dm_vs_naive: { stat: 1.013, p_value: 0.1577 },
  nested_scaled_pinball: {},
  band_offsets: { base_p10: -0.59, base_p90: 0.9, conformal_p10: -0.007, conformal_p90: 0.072 },
  candidates: [
    {
      model: 'ets',
      name: 'Holt-Winters weekly',
      eligible: true,
      selected: true,
      rank: 5,
      pinball_mean: 0.1542,
      crps: 0.388,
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
      mase: 0.83,
      coverage_p10: 0.07,
      coverage_p90: 0.82,
    },
  ],
  folds: [fold('2026-10-14'), fold('2026-10-28')],
  horizon_days: 14,
  n_points: 56,
  calibration_class: 'SMOOTH',
}

const score = (method: string, f1: number) => ({
  method,
  precision: 0.9,
  recall: 0.8,
  f1,
  detection_lag_days: 3,
  false_alarms_per_30d: 0.1,
  false_alarms: 1,
  n_signals: 9,
  n_events: 5,
})
const signalsEval: SignalsEvalOut = {
  run_id: 'R1',
  selected: 'ewma',
  n_events: 2,
  stored: { ...score('stored', 0.92), methods: ['ewma', 'rule'] },
  eval_start: '2026-03-03',
  eval_end: '2026-12-08',
  methods: [score('scan', 0.79), score('cusum', 0.84), score('ewma', 0.96), score('rule', 0.69)],
  events: {
    scan: [
      { event_id: 1, group: 'fever', start: '2026-03-19', detected: true, lag_days: 1 },
      { event_id: 2, group: 'diarrhoea', start: '2026-03-26', detected: false, lag_days: null },
    ],
    ewma: [
      { event_id: 1, group: 'fever', start: '2026-03-19', detected: true, lag_days: 1 },
      { event_id: 2, group: 'diarrhoea', start: '2026-03-26', detected: true, lag_days: 3 },
    ],
  },
  parameters: {},
}

const outbreaks: SignalRow[] = [
  {
    id: 1,
    run_id: 'R1',
    kind: 'OUTBREAK',
    date: '2026-11-13',
    therapeutic_group: 'diarrhoea',
    score: 2.2,
    method: 'EWMA',
    facility: A,
    medicine: null,
    facilities: [A],
    details: {
      method: 'EWMA',
      facility_ids: [2],
      n_facilities: 1,
      statistic: 2.213,
      threshold: 2.145,
      alarm_days: 1,
      last_alarm: '2026-11-13',
    },
  },
  {
    id: 2,
    run_id: 'R1',
    kind: 'OUTBREAK',
    date: '2026-11-10',
    therapeutic_group: 'fever',
    score: 12.3,
    method: 'SCAN',
    facility: A,
    medicine: null,
    facilities: [A, W],
    details: {
      method: 'SCAN',
      n_facilities: 2,
      radius_km: 14.2,
      window_start: '2026-11-08',
      window_end: '2026-11-10',
      observed: 30,
      expected: 10,
      relative_risk: 3,
      llr: 12.34,
      p_value: 0.001,
      n_replications: 199,
    },
  },
]

function route(url: string): unknown {
  if (url.includes('/models/metrics')) return metrics
  if (url.includes('/models/backtest/')) return backtest
  if (url.includes('/signals/eval')) return signalsEval
  if (url.includes('/signals') && url.includes('OUTBREAK')) return outbreaks
  if (url.includes('/signals')) return []
  if (url.includes('/engine/runs')) return []
  return {}
}

describe('Models page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('tells the forecast-quality story and the detector comparison from the API', async () => {
    useAuth.setState({ token: 't', user: officer })
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async (input) => new Response(JSON.stringify(route(String(input))), { status: 200 }))
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <Models />
        </MemoryRouter>
      </Providers>,
    )
    // Tiles and calibration (tour target).
    expect(await screen.findByText('+21.5%', undefined, { timeout: 8000 })).toBeInTheDocument()
    const cal = document.querySelector('[data-tour="tour-models-calibration"]') as HTMLElement
    expect(cal).not.toBeNull()
    expect(within(cal).getByRole('table')).toHaveTextContent('90.8%')
    // Honest nested-selection note.
    expect(
      screen.getByText(/the production rule ties the simple class rule \(0\.2931 vs 0\.2932\)/),
    ).toBeInTheDocument()
    // Backtest viewer defaults to Facility A x Medicine X.
    expect(
      await screen.findByText('Not significantly better than seasonal naive (p = 0.158)', undefined, { timeout: 8000 }),
    ).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('/models/backtest/2/3'))).toBe(true)
    const board = screen.getByRole('table', { name: 'Candidate scoreboard' })
    expect(within(board).getByText('Selected')).toBeInTheDocument()
    expect(within(board).getByText('Lowest loss of all six')).toBeInTheDocument()
    expect(screen.getByText(/only if its pinball loss is at least 5% lower/)).toBeInTheDocument()
    expect(screen.getAllByRole('figure').length).toBeGreaterThanOrEqual(2)
    // Detector comparison: EWMA selected, stored union, timeline with a miss.
    const det = await screen.findByRole(
      'table',
      { name: 'Outbreak detection: four methods, one ground truth' },
      { timeout: 8000 },
    )
    expect(within(det).getByText('Selected').closest('tr')).toHaveTextContent('EWMA')
    expect(within(det).getByText(/Stored: EWMA \+ Cluster rule \(D20\)/)).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Each outbreak, by method' })).toHaveTextContent('missed')
    // Outbreak rows by method (E2E needs 'OUTBREAK' visible).
    expect((await screen.findAllByText('OUTBREAK', undefined, { timeout: 8000 })).length).toBe(2)
    expect(screen.getByText('Statistic 2.213 vs threshold 2.145')).toBeInTheDocument()
    expect(screen.getByText('p = 0.001 (199 replications)')).toBeInTheDocument()
    expect(screen.getByText(/Observed 30 vs expected 10/)).toBeInTheDocument()
    // Method notes are visible, not hidden.
    expect(screen.getByText(/look-ahead/)).toBeInTheDocument()
    expect(screen.getByText(/slightly anti-conservative/)).toBeInTheDocument()
  }, 20_000)

  it('opens the series named in a deep link (/models?facility_id&medicine_id#backtest), not the default', async () => {
    useAuth.setState({ token: 't', user: officer })
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async (input) => new Response(JSON.stringify(route(String(input))), { status: 200 }))
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter initialEntries={[`/models?facility_id=${W.id}&medicine_id=${P.id}#backtest`]}>
          <Models />
        </MemoryRouter>
      </Providers>,
    )
    expect(
      await screen.findByText('Not significantly better than seasonal naive (p = 0.158)', undefined, { timeout: 8000 }),
    ).toBeInTheDocument()
    const backtests = fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u.includes('/models/backtest/'))
    expect(backtests.some((u) => u.includes(`/models/backtest/${W.id}/${P.id}`))).toBe(true)
    expect(backtests.some((u) => u.includes(`/models/backtest/${A.id}/${X.id}`))).toBe(false)
  }, 20_000)
})
