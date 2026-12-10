// "How it works": engine cards with readable formulas, live numbers, "Used on" links and the tour target;
// the selected-detector and CP-SAT trade-off lines come from the API; prettifyFormula keeps the exact text.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { MethodologyOut, SignalsEvalOut, User } from '@/api/types'
import Methodology from '@/pages/Methodology'
import { useAuth } from '@/stores/auth'
import { prettifyFormula } from './Formula'

const pharmacist: User = {
  id: 3,
  email: 'pharm.a@medrelay.demo',
  name: 'Pharmacist A',
  title: 'Pharmacist',
  role: 'PHARMACIST',
  facility_id: 2,
  facility_name: 'Jasmine Hill',
  facility_label: 'A',
  scope: 'FACILITY',
  permissions: [],
}

const data: MethodologyOut = {
  sim_date: '2026-12-09',
  label: 'Simulated data: every number below is computed from the latest engine run',
  run: {
    id: 'R20261209-e2bca3',
    sim_date: '2026-12-09',
    trigger: 'seed',
    status: 'OK',
    engine_version: '1.0.0',
    duration_ms: 6296,
    started_at: '2026-12-09T16:31:54',
    steps: [
      { name: 'forecast', status: 'ok', ms: 570 },
      { name: 'risk', status: 'ok', ms: 2398 },
    ],
  } as MethodologyOut['run'],
  data: {
    facilities: 13,
    facilities_by_type: { PHC: 8, CHC: 3 },
    medicines: 20,
    medicines_by_ved: { V: 11 },
    cold_chain_medicines: 2,
    routes: 156,
    batches: 1821,
    batches_with_stock: 344,
    units_on_hand: 33355,
    ledger_rows: 51179,
    consumption_rows: 83220,
    consumption_from: '2025-12-09',
    consumption_to: '2026-12-08',
  },
  engines: [
    {
      key: 'forecasting',
      name: 'Demand forecasting',
      technique: 'Syntetos-Boylan demand classification',
      formulas: ['ADI = days / non-zero days;  CV^2 = (sd / mean)^2', 'TSB: pi_t = pi + b(1[y>0] - pi)'],
      assumptions: ['no look-ahead'],
      validation: ['rolling-origin backtest'],
      live: { series: 248, median_mase: 0.8885, class_by_model: { SMOOTH: { 'Holt-Winters weekly': 67 } } },
    },
    {
      key: 'optimisation',
      name: 'Redistribution optimiser (OR-Tools CP-SAT)',
      technique: 'Per-medicine integer program',
      formulas: ['min alpha*sum_j VED_j*(need_j - sum x)'],
      assumptions: ['donors never go below their own safety stock'],
      validation: ['constraint checklist'],
      live: {
        proposals: 33,
        cp_sat_vs_greedy: {
          cpsat_objective: 121521,
          cpsat_trips: 31,
          cpsat_unmet_units: 392,
          cpsat_waste_units: 7,
          greedy_objective: 137297,
          greedy_trips: 48,
          greedy_unmet_units: 391,
          greedy_waste_units: 5,
        },
      },
    },
    {
      key: 'signals',
      name: 'Demand spikes and outbreak signal',
      technique: 'Per-series spike rule',
      formulas: ['spike: issues > P90 two days running'],
      assumptions: [],
      validation: [],
      live: { precision: 0.9167 },
    },
  ],
  references: [
    { group: 'Methods', items: [{ title: 'Forecasting: Principles and Practice', url: 'https://otexts.com/fpp3/' }] },
  ],
  references_source: 'curated reading list',
}

const signalsEval: SignalsEvalOut = {
  run_id: 'R1',
  selected: 'ewma',
  n_events: 5,
  stored: {
    method: 'ewma',
    methods: ['ewma', 'rule'],
    precision: 0.8462,
    recall: 1,
    f1: 0.9167,
    detection_lag_days: 2.6,
    false_alarms_per_30d: 0.21,
    false_alarms: 2,
    n_signals: 13,
    n_events: 5,
  },
  eval_start: '2026-03-03',
  eval_end: '2026-12-08',
  methods: [
    {
      method: 'scan',
      precision: 0.78,
      recall: 0.8,
      f1: 0.79,
      detection_lag_days: 3.5,
      false_alarms_per_30d: 0.2,
      false_alarms: 2,
      n_signals: 9,
      n_events: 5,
    },
    {
      method: 'ewma',
      precision: 0.92,
      recall: 1,
      f1: 0.96,
      detection_lag_days: 3,
      false_alarms_per_30d: 0.1,
      false_alarms: 1,
      n_signals: 12,
      n_events: 5,
    },
  ],
  events: {},
  parameters: {},
}

describe('How it works page', () => {
  afterEach(() => vi.restoreAllMocks())

  it('renders engine cards with formulas, live numbers, links and honest notes', async () => {
    useAuth.setState({ token: 't', user: pharmacist })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      const body = url.includes('/signals/eval') ? signalsEval : data
      return new Response(JSON.stringify(body), { status: 200 })
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter>
          <Methodology />
        </MemoryRouter>
      </Providers>,
    )
    const card = await screen.findByRole('article', { name: 'Demand forecasting' }, { timeout: 8000 })
    const grid = document.querySelector('[data-tour="tour-methodology"]')
    expect(grid).toContainElement(card)
    // Formula keeps the exact API text for screen readers (sr-only); the visual has a superscript.
    const f = within(card)
      .getByText(/^ADI = days \/ non-zero days; +CV\^2 = \(sd \/ mean\)\^2$/)
      .closest('code')!
    expect(f.querySelector('sup')?.textContent).toBe('2')
    expect(within(card).getByText('median_mase')).toBeInTheDocument()
    expect(within(card).getByText('0.8885')).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: /Used on: Models/ })).toHaveAttribute('href', '/models')
    // Data volumes and run.
    expect(screen.getByText('83,220')).toBeInTheDocument()
    expect(screen.getByText(/R20261209-e2bca3/)).toBeInTheDocument()
    // API-driven extras.
    // Scores keep two decimals ("1.00", not "1"); the stored OUTBREAK rows and the in-sample window sit next to them.
    expect(
      await screen.findByText(/Selected outbreak detector: EWMA \(precision 0.92, recall 1.00, F1 0.96\)/, undefined, {
        timeout: 8000,
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        'Stored outbreak rows (EWMA + Cluster rule (D20)): precision 0.85, recall 1.00, 2 false alarms.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/in-sample: one seed, 5 outbreaks/)).toBeInTheDocument()
    expect(
      screen.getByText(
        /CP-SAT objective 1,21,521 vs greedy 1,37,297 \(11.5% lower\), 392 vs 391 units unmet, 31 vs 48 trips, but 7 vs 5 units of waste/,
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Method notes: the honest negatives' })).toHaveTextContent(
      'ties the simple class rule',
    )
    expect(screen.getByRole('link', { name: /Forecasting: Principles and Practice/ })).toHaveAttribute(
      'target',
      '_blank',
    )
  }, 20_000)

  it('prettifies formulas without changing their meaning', () => {
    expect(prettifyFormula('min alpha*sum_j x')).toEqual(['min α*Σ', { sub: 'j' }, ' x'])
    expect(prettifyFormula('hash_{i-1} <= z^2')).toEqual(['hash', { sub: 'i-1' }, ' ≤ z', { sup: '2' }])
    expect(prettifyFormula('on_hand_j')).toEqual(['on_hand', { sub: 'j' }])
    expect(prettifyFormula('piecewise')).toEqual(['piecewise'])
    // snake_case names are not subscripted
    expect(prettifyFormula('units_at_risk = qty_on_hand')).toEqual(['units_at_risk = qty_on_hand'])
  })
})
