// Impact uncertainty: single replay first, then 20 replications upgrade the view (paired panel vs both baselines,
// intervals); the sensitivity tornado runs only on request. Fetch is routed by URL.
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { ImpactKpis, ImpactOut, PairedStats, User } from '@/api/types'
import { attributionCaption } from '@/components/impact/AnalysisPanels'
import Impact from '@/pages/Impact'
import { useAuth } from '@/stores/auth'

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Demo Admin',
  title: 'District Drug Officer',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['impact:run'],
}

const k = (so: number, extra: Partial<ImpactKpis> = {}): ImpactKpis => ({
  stockout_days: so,
  unmet_units: so * 2,
  units_expired: 10,
  value_wasted_inr: 100,
  transfers: 0,
  transport_cost_inr: 0,
  service_level: 0.99,
  ...extra,
})
const single: ImpactOut = {
  days: 90,
  seed: 42,
  label: 'Simulated outcome on simulated data',
  policies: [
    { key: 'REACTIVE', name: 'Reactive', kpis: k(600) },
    { key: 'STATIC_MAXMIN', name: 'Static max-min', kpis: k(30) },
    { key: 'MEDRELAY', name: 'MedRelay', kpis: k(12, { transfers: 100, transport_cost_inr: 60000 }) },
  ],
  replications: { count: 1, method: 'single', values: {} },
}
const stats = (mean: number, p05: number, p95: number) => ({
  mean,
  std: 1,
  p05,
  p50: mean,
  p95,
  min: p05,
  max: p95,
  mean_ci95_low: mean - 1,
  mean_ci95_high: mean + 1,
})
const paired = (diff: number, p05: number, p95: number): PairedStats => ({
  diff_mean: diff,
  diff_std: 4.5,
  ci95_low: diff - 2,
  ci95_high: diff + 2,
  p05,
  p95,
  win_share: 1,
  tie_share: 0,
  loss_share: 0,
  sign_test_p: 1.907e-6,
})
const unc = (so: [number, number, number]) => ({
  stockout_days: stats(...so),
  unmet_units: stats(so[0] * 2, so[1] * 2, so[2] * 2),
  value_wasted_inr: stats(100, 90, 110),
})
const twenty: ImpactOut = {
  ...single,
  replications: { count: 20, method: 'crn', values: {} },
  uncertainty: {
    REACTIVE: unc([635.7, 612, 657.1]),
    STATIC_MAXMIN: unc([29.95, 23.9, 38]),
    MEDRELAY: unc([11.7, 6.9, 18.1]),
  },
  paired: {
    MEDRELAY_vs_STATIC_MAXMIN: { stockout_days: paired(-18.25, -23.25, -9.85) },
    MEDRELAY_vs_REACTIVE: { stockout_days: paired(-624, -646.55, -600.85) },
  },
  cost_effectiveness: {
    MEDRELAY_vs_STATIC_MAXMIN: {
      inr_per_stockout_day_avoided: { estimate: 3258.2, ci95_low: 2972.8, ci95_high: 3644.6 },
    },
    MEDRELAY_vs_REACTIVE: { inr_per_stockout_day_avoided: { estimate: 95.29, ci95_low: 91.9, ci95_high: 98.89 } },
  },
  attribution: {
    method: 'ablation',
    ablation_policy: { key: 'MEDRELAY_NO_TRANSFERS', name: 'MedRelay without transfers' },
    stockout_days: {
      forecasting: { diff_mean: 4.8, ci95_low: 2.08, ci95_high: 7.52 },
      transfers: { diff_mean: -23.05, ci95_low: -25.76, ci95_high: -20.34 },
    },
  },
}
const sensitivity: ImpactOut = {
  ...twenty,
  sensitivity: {
    replications: 5,
    method: 'one at a time',
    baseline: { medrelay_stockout_days: 8.8, reactive_stockout_days: 633.6, gap_stockout_days: 624.8 },
    rows: [
      {
        parameter: 'facility_lead_time_days',
        label: 'Facility lead time',
        unit: 'days',
        baseline_value: 7,
        low: {
          value: 3.5,
          medrelay_stockout_days: 41,
          reactive_stockout_days: 423.8,
          gap_stockout_days: 382.8,
          delta_medrelay_stockout_days: 32.2,
          delta_gap_stockout_days: -242,
        },
        high: {
          value: 10.5,
          medrelay_stockout_days: 13.6,
          reactive_stockout_days: 878.6,
          gap_stockout_days: 865,
          delta_medrelay_stockout_days: 4.8,
          delta_gap_stockout_days: 240.2,
        },
        swing_medrelay_stockout_days: 27.4,
        swing_gap_stockout_days: 482.2,
      },
    ],
    ranking_medrelay: ['facility_lead_time_days'],
    ranking_gap: ['facility_lead_time_days'],
  },
}

function renderPage() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter>
        <Impact />
      </MemoryRouter>
    </Providers>,
  )
}

describe('Impact uncertainty: replications, both baselines, sensitivity', () => {
  afterEach(() => vi.restoreAllMocks())

  it('shows one replay first, computes 20 replications only when asked, then upgrades with paired stats', async () => {
    useAuth.setState({ token: 't', user: admin })
    let release: (() => void) | null = null
    const gate = new Promise<void>((r) => (release = r))
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('replications=1&') || url.endsWith('replications=1'))
        return new Response(JSON.stringify(single), { status: 200 })
      await gate
      return new Response(JSON.stringify(twenty), { status: 200 })
    })
    renderPage()
    // The heavy run never starts on its own (it slows every other request on a small server).
    const ask = await screen.findByRole('button', { name: 'Show uncertainty (20 replications)' }, { timeout: 8000 })
    expect(String(fetchMock.mock.calls[0][0])).toContain('replications=1')
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('replications=20'))).toBe(false)
    // The price sits next to the gain: transport vs both baselines (single replay: no ratio yet).
    expect(
      screen.getByText(/^The price: .* of transport for MedRelay \(static max-min .*, reactive .*\)\.$/),
    ).toBeInTheDocument()
    fireEvent.click(ask)
    expect(await screen.findByText(/Computing 20 replications/, undefined, { timeout: 8000 })).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('replications=20'))).toBe(true)
    expect(screen.getAllByText('Single replay (replication 0)', { exact: false }).length).toBeGreaterThan(0)
    release!()
    // Upgraded: the paired line vs the strong baseline and the paired panel for both baselines.
    expect(
      (await screen.findAllByText(/better in 20 of 20 replications/, undefined, { timeout: 8000 })).length,
    ).toBeGreaterThan(0)
    const panel = document.querySelector('[data-tour="tour-impact-uncertainty"]') as HTMLElement
    expect(panel).not.toBeNull()
    expect(within(panel).getByRole('table', { name: 'vs static max-min (strong baseline)' })).toHaveTextContent(
      '−18.25',
    )
    expect(within(panel).getByRole('table', { name: 'vs reactive ordering (weak baseline)' })).toHaveTextContent(
      '20 of 20',
    )
    expect(screen.getByText('₹3,258')).toBeInTheDocument()
    expect(screen.getByText(/about ₹3,258 per stock-out day avoided vs static max-min\.$/)).toBeInTheDocument()
    // Forecasting CI [+2.08, +7.52] is above zero: the caption says "slightly worse", matching the bar.
    expect(
      screen.getByText(
        /The gain comes from transfers\. Across these replications the forecasting step alone is slightly worse/,
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show uncertainty (20 replications)' })).toBeNull()
    expect(screen.getByText(/20 demand replications/, { selector: 'span' })).toBeInTheDocument()
    expect(screen.getAllByText('Simulated outcome on simulated data').length).toBeGreaterThan(0)
  }, 20_000)

  it('runs the sensitivity analysis only when asked and footnotes the lead-time finding', async () => {
    useAuth.setState({ token: 't', user: admin })
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('sensitivity=true')) return new Response(JSON.stringify(sensitivity), { status: 200 })
      if (url.includes('replications=20')) return new Response(JSON.stringify(twenty), { status: 200 })
      return new Response(JSON.stringify(single), { status: 200 })
    })
    renderPage()
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show uncertainty (20 replications)' }, { timeout: 8000 }),
    )
    await screen.findAllByText(/better in 20 of 20 replications/, undefined, { timeout: 8000 })
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('sensitivity=true'))).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Run sensitivity analysis' }))
    expect(
      await screen.findByText(
        /shorter lead time \(3.5 days\) gives MedRelay more stock-out days \(41 vs 8.8\)/,
        undefined,
        { timeout: 8000 },
      ),
    ).toBeInTheDocument()
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('sensitivity=true'))).toBe(true)
    expect(screen.getByRole('tab', { name: 'Gap to reactive' })).toBeInTheDocument()
  }, 20_000)

  it('never shows an invalidated 20-replication result as current (state changed by a workflow action)', async () => {
    useAuth.setState({ token: 't', user: admin })
    let calls20 = 0
    let release: (() => void) | null = null
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('replications=1&') || url.endsWith('replications=1'))
        return new Response(JSON.stringify(single), { status: 200 })
      calls20 += 1
      if (calls20 > 1) await new Promise<void>((r) => (release = r))
      return new Response(JSON.stringify(twenty), { status: 200 })
    })
    const qc = makeQueryClient()
    render(
      <Providers client={qc}>
        <MemoryRouter>
          <Impact />
        </MemoryRouter>
      </Providers>,
    )
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show uncertainty (20 replications)' }, { timeout: 8000 }),
    )
    await screen.findAllByText(/better in 20 of 20 replications/, undefined, { timeout: 8000 })
    // A dispatch / receipt / day advance invalidates 'impact': the old intervals give way to the computing note.
    // (not awaited: the refetch it starts is held open until release())
    act(() => {
      void qc.invalidateQueries({ queryKey: ['impact'] })
    })
    expect(await screen.findByText(/Computing 20 replications/, undefined, { timeout: 8000 })).toBeInTheDocument()
    expect(screen.queryByText(/better in 20 of 20 replications/)).toBeNull()
    act(() => release!())
    expect(
      (await screen.findAllByText(/better in 20 of 20 replications/, undefined, { timeout: 8000 })).length,
    ).toBeGreaterThan(0)
  }, 20_000)

  it('picks the attribution caption from the forecasting interval, never contradicting the bars', () => {
    expect(attributionCaption({ ci95_low: 2.08, ci95_high: 7.52 }, 4.8, 20)).toBe('captionWorse')
    expect(attributionCaption({ ci95_low: -2.04, ci95_high: 0.84 }, -0.6, 20)).toBe('captionNone') // 30 days
    expect(attributionCaption({ ci95_low: -1.58, ci95_high: 1.78 }, 0.1, 20)).toBe('captionNone') // 60 days
    expect(attributionCaption({ ci95_low: -3, ci95_high: -0.5 }, -1.7, 20)).toBe('captionBetter')
    expect(attributionCaption(undefined, 2, 1)).toBe('captionWorseSingle')
    expect(attributionCaption(undefined, -2, 1)).toBe('captionBetterSingle')
    expect(attributionCaption(undefined, 0, 1)).toBe('captionSameSingle')
  })
})
