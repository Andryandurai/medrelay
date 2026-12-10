// ImpactTable: KPI x policy table for POST /sim/impact results. The best policy per KPI is marked with an icon +
// "best" text (never colour alone); the last two columns are MedRelay's relative change vs static max-min (the strong
// baseline) and vs the reactive policy. With R > 1 replications each cell is the mean over the
// replications with the 90% replication range [p05–p95] beneath it.
// Props: data (ImpactOut), className.
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Trophy } from 'lucide-react'
import type { ImpactOut } from '@/api/types'
import { formatPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { bestPolicies, changeVs, formatKpi, IMPACT_KPIS, kpiValue, replicationCount, type Direction } from './kpis'

function Change({ change, better }: { change: number | null; better: Direction }) {
  if (change === null) return <>—</>
  const improved = better === 'neutral' ? null : better === 'lower' ? change < 0 : change > 0
  return (
    <span
      className={cn(
        'inline-flex items-center justify-end gap-0.5 font-medium',
        improved === true && 'text-brand-ink',
        improved === false && 'text-muted',
      )}
    >
      {change < 0 ? <ArrowDown className="size-3.5" aria-hidden /> : <ArrowUp className="size-3.5" aria-hidden />}
      {formatPercent(Math.abs(change))}
    </span>
  )
}

export function ImpactTable({ data, className }: { data: ImpactOut; className?: string }) {
  const { t } = useTranslation()
  const policies = data.policies
  const withReps = replicationCount(data) > 1
  const hasBaselines = policies.some((p) => p.key === 'MEDRELAY')
  // "best" is judged on the shown values (means when R > 1).
  const shown = policies.map((p) => ({
    ...p,
    kpis: Object.fromEntries(
      IMPACT_KPIS.map((k) => [k.key, kpiValue(data, p.key, k.key) ?? p.kpis[k.key]]),
    ) as typeof p.kpis,
  }))
  return (
    <div className={cn('relative w-full overflow-x-auto', className)}>
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">{t('impact.table')}</caption>
        <thead className="bg-surface-2/70 text-xs text-muted">
          <tr>
            <th scope="col" className="px-3 py-2.5 text-left font-semibold">
              {t('impact.measure')}
            </th>
            {policies.map((p) => (
              <th
                key={p.key}
                scope="col"
                className={cn('px-3 py-2.5 text-right font-semibold', p.key === 'MEDRELAY' && 'text-brand-ink')}
              >
                {p.name}
              </th>
            ))}
            {hasBaselines && (
              <>
                <th scope="col" className="px-3 py-2.5 text-right font-semibold">
                  {t('impact.vsMaxmin')}
                </th>
                <th scope="col" className="px-3 py-2.5 text-right font-semibold">
                  {t('impact.vsReactive')}
                </th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {IMPACT_KPIS.map((k) => {
            const best = bestPolicies(shown, k.key, k.better)
            return (
              <tr key={k.key} className="border-t border-line">
                <th scope="row" className="px-3 py-2.5 text-left font-medium">
                  {t(`impact.kpi.${k.key}`)}
                  <span className="block text-xs font-normal text-subtle">{t(`impact.${k.better}`)}</span>
                </th>
                {policies.map((p) => {
                  const isBest = best.includes(p.key)
                  const u = withReps ? data.uncertainty?.[p.key]?.[k.key] : undefined
                  return (
                    <td
                      key={p.key}
                      className={cn(
                        'px-3 py-2.5 text-right tabular-nums',
                        p.key === 'MEDRELAY' && 'bg-brand-soft/40',
                        isBest && 'font-semibold',
                      )}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        {isBest && <Trophy className="size-3.5 text-brand-ink" aria-hidden />}
                        {formatKpi(k.key, kpiValue(data, p.key, k.key))}
                        {isBest && <span className="sr-only">({t('impact.best')})</span>}
                      </span>
                      {u && Number.isFinite(u.p05) && Number.isFinite(u.p95) && u.p05 !== u.p95 && (
                        <span className="block text-xs font-normal text-subtle">
                          [{formatKpi(k.key, u.p05, true)}–{formatKpi(k.key, u.p95, true)}]
                        </span>
                      )}
                    </td>
                  )
                })}
                {hasBaselines && (
                  <>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      <Change change={changeVs(data, k.key, 'STATIC_MAXMIN')} better={k.better} />
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      <Change change={changeVs(data, k.key, 'REACTIVE')} better={k.better} />
                    </td>
                  </>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
