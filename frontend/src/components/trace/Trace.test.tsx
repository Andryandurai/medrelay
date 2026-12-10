// TraceButton / TraceDrawer: fetch only when opened, render run + params (changed badge) + series + lineage,
// a redacted other-facility series as a muted card, the stock-moved warning, and keep clicks out of parent rows.
import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { TraceOut } from '@/api/types'
import { TraceButton } from '.'

const trace: TraceOut = {
  subject: {
    type: 'proposal',
    id: '3',
    facilities: [
      { id: 3, code: 'CHC-01', name: 'Kingfisher Bend CHC', label: 'B' },
      { id: 2, code: 'DH-01', name: 'Jasmine Hill DH', label: 'A' },
    ],
    medicine: {
      id: 3,
      code: 'AMX500',
      name: 'Amoxicillin 500 mg',
      display_name: 'Medicine X',
      label: 'X',
      ved_class: 'V',
      cold_chain: false,
      unit: 'capsule',
    },
    values: { status: 'PROPOSED', qty: 16, constraint_checks: { passed: 6, total: 6 } },
  },
  run: {
    id: 'R20261209-f974ef',
    sim_date: '2026-12-09',
    trigger: 'seed',
    status: 'OK',
    engine_version: '1.0.0',
    started_at: '2026-12-09T10:00:00',
    finished_at: '2026-12-09T10:00:05',
    duration_ms: 5120,
    is_latest: true,
    steps: [
      { name: 'forecast', status: 'ok', ms: 900 },
      { name: 'optimise', status: 'ok', ms: 3147 },
    ],
  },
  inputs: {
    params: { max_transfer_km: 60, mc_paths: 1000 },
    params_source: 'reconstructed from audit row 9 (settings changed after the run)',
    params_changed_since_run: ['max_transfer_km'],
    risk_horizons_days: null,
    series: [
      {
        facility: { id: 2, code: 'DH-01', name: 'Jasmine Hill DH', label: 'A' },
        role: 'receiver',
        redacted: false,
        forecast: {
          model: 'Holt-Winters weekly',
          demand_class: 'SMOOTH',
          adi: 1.09,
          cv2: 0.16,
          mean_daily: 1.21,
          sd_daily: 0.9,
          trend_pct: 24.1,
          seasonal_factor: 1,
          low_confidence: false,
          backtest: { mase: 0.93, wape: 0.4, p90_coverage: 0.9, naive_mase: 1.08, beats_naive: true },
        },
        history: {
          window: { from: '2026-06-12', to: '2026-12-08', days: 180, stats_window_days: 90 },
          observed_days: 180,
          missing_days: 0,
          zero_days: 15,
          total_issued: 213,
          total_unmet: 0,
          stockout_days: 0,
          first_date: '2026-06-12',
          last_date: '2026-12-08',
          last_14_days: [
            { date: '2026-12-07', issued: 2, unmet: 0 },
            { date: '2026-12-08', issued: 1, unmet: 0 },
          ],
        },
        batches: {
          at_run: [],
          current: [{ batch_id: 7, lot_no: 'LOT-7', expiry_date: '2027-03-01', qty_on_hand: 5 }],
          note: '',
        },
        incoming_shipments: [{ id: 1, qty: 60, expected_date: '2026-12-24', source: 'REPLENISHMENT', ref_id: null }],
        last_data_update: '2026-12-08',
        rng_stream: null,
        stock_check: { on_hand_at_run: 5, incoming_at_run: 60, usable_on_hand_now: 3, changed_since_run: true },
      },
      {
        facility: { id: 3, code: 'CHC-01', name: 'Kingfisher Bend CHC', label: 'B' },
        role: 'donor',
        redacted: true,
        note: 'another facility',
      },
    ],
  },
  lineage: [
    {
      step: 'validate',
      status: 'ok',
      ms: 12,
      produced: 'data freshness and data-quality flags',
      table: null,
      summary: {},
    },
    {
      step: 'optimise',
      status: 'ok',
      ms: 3147,
      produced: 'CP-SAT transfer proposals (greedy fallback)',
      table: 'transfer_proposals',
      summary: {},
    },
  ],
  method: { formulas: ['min alpha*sum VED*(need - received) + beta*waste'] },
  explanation_method: { method: 'TEMPLATE', llm_enabled: false },
  alternatives_considered: [
    {
      facility_id: null,
      available_units: null,
      distance_km: 27.4,
      reason_key: 'HIGHER_COST',
      reason: null,
      redacted: true,
    },
  ],
  constraint_checks: [{ key: 'safety', label: 'Donor keeps safety stock', passed: true, detail: '', values: {} }],
}

function renderInRow(onRowClick: () => void) {
  return render(
    <Providers client={makeQueryClient()}>
      <div onClick={onRowClick} data-testid="row">
        <TraceButton type="proposal" id={3} what="Facility B → Facility A · Medicine X" />
      </div>
    </Providers>,
  )
}

describe('TraceButton / TraceDrawer', () => {
  afterEach(() => vi.restoreAllMocks())

  it('fetches only when opened and renders the provenance sections', async () => {
    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(async () => new Response(JSON.stringify(trace), { status: 200 }))
    const rowClick = vi.fn()
    renderInRow(rowClick)
    expect(fetchMock).not.toHaveBeenCalled()
    fireEvent.click(
      screen.getByRole('button', { name: 'Trace how this was computed: Facility B → Facility A · Medicine X' }),
    )
    expect(rowClick).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog', { name: /How this was computed · Transfer proposal/ })
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/v1/trace/proposal/3')
    expect(await within(dialog).findByText('R20261209-f974ef')).toBeInTheDocument()
    expect(within(dialog).getByText('Latest run')).toBeInTheDocument()
    expect(within(dialog).getByText('changed since run')).toBeInTheDocument()
    expect(within(dialog).getByText('Holt-Winters weekly')).toBeInTheDocument()
    expect(within(dialog).getByText(/Stock moved since the run: 5 at run, 3 now/)).toBeInTheDocument()
    expect(
      within(dialog).getByText('Other facility: stock and history are visible to network roles only.'),
    ).toBeInTheDocument()
    expect(within(dialog).getByText('Hidden for your role')).toBeInTheDocument()
    expect(within(dialog).getByText('transfer_proposals')).toBeInTheDocument()
    expect(within(dialog).getByText('Written from the computed facts (template)')).toBeInTheDocument()
    expect(within(dialog).getByText('1 of 1 passed')).toBeInTheDocument()
    // clicks inside the drawer do not reach the row (portal bubbling)
    fireEvent.click(within(dialog).getByText('Holt-Winters weekly'))
    expect(rowClick).not.toHaveBeenCalled()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows an error state when the trace cannot be loaded', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      async () => new Response(JSON.stringify({ detail: 'Unknown proposal 3' }), { status: 404 }),
    )
    renderInRow(() => {})
    fireEvent.click(screen.getByRole('button', { name: /Trace how this was computed/ }))
    expect(await screen.findByText('Unknown proposal 3')).toBeInTheDocument()
  })
})
