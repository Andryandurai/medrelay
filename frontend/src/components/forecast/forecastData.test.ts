import { describe, expect, it } from 'vitest'
import type { ForecastOut, Proposal, RiskRow } from '@/api/types'
import { arcsFromTransfers } from '@/components/command/NetworkPulse'
import { briefingHref } from '@/components/command/BriefingCard'
import { addDaysIso, diffDaysIso } from './dates'
import { buildDemandRows, buildStockRows, chartStats, stockoutDateP50 } from './forecastData'

const fac = { id: 1, code: 'FA', name: 'Facility A', label: 'A' }
const med = {
  id: 7,
  code: 'MX',
  name: 'Amoxicillin 500 mg',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'tablet',
}

function risk(over: Partial<RiskRow> = {}): RiskRow {
  return {
    id: 11,
    run_id: 'r1',
    facility: fac,
    medicine: med,
    on_hand: 40,
    incoming_qty: 0,
    daily_p50: 10,
    days_of_cover: 4,
    lead_time_days: 7,
    p_stockout_7d: 0.9,
    p_stockout_14d: 0.95,
    p_stockout_30d: 0.99,
    days_p10: 3,
    days_p50: 4,
    days_p90: 6,
    stockout_date_p50: null,
    level: 'CRITICAL',
    sort_score: 1,
    ...over,
  }
}

function forecast(over: Partial<ForecastOut> = {}): ForecastOut {
  return {
    facility: fac,
    medicine: med,
    run_id: 'r1',
    sim_date: '2026-12-09',
    history: [
      { date: '2026-12-08', qty_issued: 12, demand_recorded: 12, stockout: false },
      { date: '2026-12-07', qty_issued: 0, demand_recorded: 8, stockout: true },
    ],
    forecast: [
      { date: '2026-12-10', p10: 8, p50: 10, p90: 14 },
      { date: '2026-12-11', p10: 9, p50: 11, p90: 15 },
    ],
    projected_stock: [
      { date: '2026-12-10', p10: 20, p50: 30, p90: 34 },
      { date: '2026-12-11', p10: -5, p50: 19, p90: 25 },
    ],
    incoming: [{ date: '2026-12-11', qty: 100, source: 'PO' }],
    risk: risk(),
    model: null,
    batches: [],
    ...over,
  }
}

describe('dates', () => {
  it('adds and diffs calendar days across month ends', () => {
    expect(addDaysIso('2026-12-30', 3)).toBe('2027-01-02')
    expect(diffDaysIso('2026-12-09', '2026-12-13')).toBe(4)
  })
})

describe('forecast chart data', () => {
  it('merges history and forecast in date order with a P10-P90 band', () => {
    const rows = buildDemandRows(forecast())
    expect(rows.map((r) => r.date)).toEqual(['2026-12-07', '2026-12-08', '2026-12-10', '2026-12-11'])
    expect(rows[0]).toMatchObject({ issued: 0, stockout: true, p50: null, band: null })
    expect(rows[2]).toMatchObject({ issued: null, p50: 10, band: [8, 14] })
  })

  it('clamps projected stock at zero and adds incoming quantities', () => {
    const rows = buildStockRows(forecast())
    expect(rows[1]).toMatchObject({ date: '2026-12-11', stockP50: 19, stockBand: [0, 25], incoming: 100 })
  })

  it('uses the risk P50 date, else sim date + days_p50, else null', () => {
    expect(stockoutDateP50(forecast({ risk: risk({ stockout_date_p50: '2026-12-14' }) }))).toBe('2026-12-14')
    expect(stockoutDateP50(forecast())).toBe('2026-12-13')
    expect(stockoutDateP50(forecast({ risk: null }))).toBeNull()
  })

  it('derives the aria summary numbers from the response', () => {
    expect(chartStats(forecast())).toEqual({
      histDays: 2,
      avgIssued: 6,
      stockoutDays: 1,
      avgForecast: 10.5,
      stockoutDate: '2026-12-13',
      incomingCount: 1,
    })
  })
})

describe('command centre helpers', () => {
  const base = { from_facility: { ...fac, lat: 11, lon: 78 }, to_facility: { ...fac, id: 2, lat: 11.2, lon: 78.3 } }
  const p = (id: number, status: string, received?: string) =>
    ({ ...base, id, status, received_sim_date: received ?? null }) as unknown as Proposal

  it('shows moving transfers and recently received ones as arcs', () => {
    const arcs = arcsFromTransfers(
      [
        p(1, 'APPROVED'),
        p(2, 'IN_TRANSIT'),
        p(3, 'RECEIVED', '2026-12-08'),
        p(4, 'RECEIVED', '2026-11-20'),
        p(5, 'REJECTED'),
        p(6, 'PROPOSED'),
      ],
      '2026-12-09',
    )
    expect(arcs.map((a) => a.id)).toEqual([1, 2, 3])
    expect(arcs[0]).toMatchObject({ from: { lat: 11, lon: 78 }, to: { lat: 11.2, lon: 78.3 }, status: 'APPROVED' })
  })

  it('maps briefing actions to in-app routes', () => {
    const item = { facility: fac, medicine: med }
    expect(briefingHref({ ...item, action: { type: 'OPEN_PROPOSAL', id: '42', label: '' } })).toBe('/redistribution?proposal=42')
    expect(briefingHref({ ...item, action: { type: 'OPEN_RISK', id: '11', label: '' } })).toBe('/medicine/1/7')
    expect(briefingHref({ ...item, action: { type: 'OPEN_EXPIRY', id: null, label: '' } })).toBe('/expiry?facility_id=1')
    expect(briefingHref({ facility: null, medicine: null, action: { type: 'OPEN_PROCUREMENT', id: null, label: '' } })).toBe(
      '/procurement',
    )
  })
})
