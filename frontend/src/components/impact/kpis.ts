// Impact KPI metadata: order, direction (lower/higher is better) and formatting for POST /sim/impact results.
import type { ImpactKpis, ImpactOut } from '@/api/types'
import { formatINR, formatNumber, formatPercent } from '@/lib/format'

export type KpiKey = keyof ImpactKpis
export type Direction = 'lower' | 'higher' | 'neutral'

export const IMPACT_KPIS: { key: KpiKey; better: Direction }[] = [
  { key: 'stockout_days', better: 'lower' },
  { key: 'unmet_units', better: 'lower' },
  { key: 'units_expired', better: 'lower' },
  { key: 'value_wasted_inr', better: 'lower' },
  { key: 'service_level', better: 'higher' },
  { key: 'transfers', better: 'neutral' },
  { key: 'transport_cost_inr', better: 'neutral' },
]

/** Service level may arrive as a 0..1 share or a 0..100 percent; normalise to a share. */
export function serviceShare(v: number): number {
  return v > 1 ? v / 100 : v
}

export function formatKpi(key: KpiKey, v: number | null | undefined, compact = false): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
  if (key === 'value_wasted_inr' || key === 'transport_cost_inr') return formatINR(v, { compact })
  // Two decimals: replication ranges such as 99.90%–99.97% must not round up to a 100% that no replication reached.
  if (key === 'service_level') return formatPercent(serviceShare(v), 2)
  // Counts: integers for a single replay; means and paired differences over replications keep up to 2 decimals.
  return formatNumber(v, 2)
}

/** Keys of the policies with the best value for a KPI (empty for neutral KPIs or ties across all). */
export function bestPolicies(policies: ImpactOut['policies'], key: KpiKey, better: Direction): string[] {
  if (better === 'neutral' || policies.length === 0) return []
  const vals = policies.map((p) => p.kpis[key]).filter((v): v is number => typeof v === 'number')
  if (vals.length === 0) return []
  const target = better === 'lower' ? Math.min(...vals) : Math.max(...vals)
  const winners = policies.filter((p) => p.kpis[key] === target).map((p) => p.key)
  return winners.length === policies.length ? [] : winners
}

/** Relative change of MedRelay vs the reactive policy (e.g. -0.82 = 82% fewer). null when not computable. */
export function changeVsReactive(policies: ImpactOut['policies'], key: KpiKey): number | null {
  const base = policies.find((p) => p.key === 'REACTIVE')?.kpis[key]
  const mr = policies.find((p) => p.key === 'MEDRELAY')?.kpis[key]
  if (typeof base !== 'number' || typeof mr !== 'number' || base === 0) return null
  return (mr - base) / Math.abs(base)
}

/** Number of demand replications behind a result (1 when the field is absent). */
export function replicationCount(data: Pick<ImpactOut, 'replications'> | null | undefined): number {
  const n = data?.replications?.count
  return typeof n === 'number' && n > 0 ? n : 1
}

/**
 * The value the page shows for a policy x KPI: the mean over the replications when R > 1 (uncertainty[p][k].mean),
 * otherwise replication 0 (policies[].kpis[k]).
 */
export function kpiValue(data: ImpactOut, policy: string, key: KpiKey): number | null {
  if (replicationCount(data) > 1) {
    const m = data.uncertainty?.[policy as keyof NonNullable<ImpactOut['uncertainty']>]?.[key]?.mean
    if (typeof m === 'number' && Number.isFinite(m)) return m
  }
  const v = data.policies.find((p) => p.key === policy)?.kpis[key]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/** Relative change of MedRelay vs a baseline policy (-0.6 = 60% fewer); null when the baseline is 0 or missing. */
export function changeVs(data: ImpactOut, key: KpiKey, baseline: 'REACTIVE' | 'STATIC_MAXMIN'): number | null {
  const base = kpiValue(data, baseline, key)
  const mr = kpiValue(data, 'MEDRELAY', key)
  if (base === null || mr === null || base === 0) return null
  return (mr - base) / Math.abs(base)
}

/** Paired stats MedRelay minus baseline for a KPI, only when there is more than one replication. */
export function pairedFor(data: ImpactOut, key: KpiKey, baseline: 'REACTIVE' | 'STATIC_MAXMIN') {
  if (replicationCount(data) < 2) return null
  return data.paired?.[`MEDRELAY_vs_${baseline}`]?.[key] ?? null
}
