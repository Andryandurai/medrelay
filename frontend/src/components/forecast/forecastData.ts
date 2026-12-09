// Pure helpers that turn a ForecastOut (GET /forecasts/{f}/{m}) into chart rows and a text summary.
// No numbers are invented: every value is copied or averaged from the API response.
import type { ForecastOut } from '@/api/types'
import { addDaysIso } from './dates'

export type DemandRow = {
  date: string
  issued: number | null // history bars
  stockout: boolean
  p50: number | null // forecast line
  band: [number, number] | null // forecast P10..P90
}

export type StockRow = {
  date: string
  stockP50: number | null
  stockBand: [number, number] | null
  incoming: number | null
}

/** Demand panel rows: history (issued, stockout flags) followed by the forecast band. Sorted by date. */
export function buildDemandRows(f: Pick<ForecastOut, 'history' | 'forecast'>): DemandRow[] {
  const map = new Map<string, DemandRow>()
  const row = (date: string): DemandRow => {
    let r = map.get(date)
    if (!r) {
      r = { date, issued: null, stockout: false, p50: null, band: null }
      map.set(date, r)
    }
    return r
  }
  for (const h of f.history ?? []) {
    const r = row(h.date)
    r.issued = h.qty_issued
    r.stockout = !!h.stockout
  }
  for (const p of f.forecast ?? []) {
    const r = row(p.date)
    r.p50 = p.p50
    r.band = [Math.min(p.p10, p.p90), Math.max(p.p10, p.p90)]
  }
  return [...map.values()].sort((a, b) => a.date.localeCompare(b.date))
}

/** Stock panel rows: projected stock band (P10..P90) and incoming shipment quantities by date. */
export function buildStockRows(f: Pick<ForecastOut, 'projected_stock' | 'incoming'>): StockRow[] {
  const map = new Map<string, StockRow>()
  const row = (date: string): StockRow => {
    let r = map.get(date)
    if (!r) {
      r = { date, stockP50: null, stockBand: null, incoming: null }
      map.set(date, r)
    }
    return r
  }
  for (const p of f.projected_stock ?? []) {
    const r = row(p.date)
    r.stockP50 = Math.max(p.p50, 0)
    r.stockBand = [Math.max(Math.min(p.p10, p.p90), 0), Math.max(p.p10, p.p90, 0)]
  }
  for (const i of f.incoming ?? []) {
    const r = row(i.date)
    r.incoming = (r.incoming ?? 0) + i.qty
  }
  return [...map.values()].sort((a, b) => a.date.localeCompare(b.date))
}

/** Stockout P50 date: from the risk row, else sim_date + days_p50, else null. */
export function stockoutDateP50(f: Pick<ForecastOut, 'risk' | 'sim_date'>): string | null {
  if (f.risk?.stockout_date_p50) return f.risk.stockout_date_p50
  if (f.risk && typeof f.risk.days_p50 === 'number') return addDaysIso(f.sim_date, Math.round(f.risk.days_p50))
  return null
}

export type ChartStats = {
  histDays: number
  avgIssued: number | null
  stockoutDays: number
  avgForecast: number | null
  stockoutDate: string | null
  incomingCount: number
}

const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null)

/** Numbers for the chart's aria-label text summary (all derived from the API response). */
export function chartStats(f: ForecastOut): ChartStats {
  const hist = f.history ?? []
  return {
    histDays: hist.length,
    avgIssued: mean(hist.map((h) => h.qty_issued)),
    stockoutDays: hist.filter((h) => h.stockout).length,
    avgForecast: mean((f.forecast ?? []).map((p) => p.p50)),
    stockoutDate: stockoutDateP50(f),
    incomingCount: (f.incoming ?? []).length,
  }
}
