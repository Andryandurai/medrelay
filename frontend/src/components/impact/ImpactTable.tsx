// ImpactTable: KPI x policy table for POST /sim/impact results. The best policy per KPI is marked with an icon +
// "best" text (never colour alone); the last column is MedRelay's relative change vs the reactive policy.
// Props: policies (ImpactOut['policies']), className.
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Trophy } from 'lucide-react'
import type { ImpactOut } from '@/api/types'
import { formatPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { bestPolicies, changeVsReactive, formatKpi, IMPACT_KPIS } from './kpis'

export function ImpactTable({ policies, className }: { policies: ImpactOut['policies']; className?: string }) {
  const { t } = useTranslation()
  const hasReactive = policies.some((p) => p.key === 'REACTIVE') && policies.some((p) => p.key === 'MEDRELAY')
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
            {hasReactive && (
              <th scope="col" className="px-3 py-2.5 text-right font-semibold">
                {t('impact.vsReactive')}
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {IMPACT_KPIS.map((k) => {
            const best = bestPolicies(policies, k.key, k.better)
            const change = changeVsReactive(policies, k.key)
            const improved =
              change === null || k.better === 'neutral' ? null : k.better === 'lower' ? change < 0 : change > 0
            return (
              <tr key={k.key} className="border-t border-line">
                <th scope="row" className="px-3 py-2.5 text-left font-medium">
                  {t(`impact.kpi.${k.key}`)}
                  <span className="block text-xs font-normal text-subtle">{t(`impact.${k.better}`)}</span>
                </th>
                {policies.map((p) => {
                  const isBest = best.includes(p.key)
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
                        {formatKpi(k.key, p.kpis[k.key])}
                        {isBest && <span className="sr-only">({t('impact.best')})</span>}
                      </span>
                    </td>
                  )
                })}
                {hasReactive && (
                  <td className="px-3 py-2.5 text-right tabular-nums">
                    {change === null ? (
                      '—'
                    ) : (
                      <span
                        className={cn(
                          'inline-flex items-center justify-end gap-0.5 font-medium',
                          improved === true && 'text-low-fg',
                          improved === false && 'text-critical-fg',
                        )}
                      >
                        {change < 0 ? <ArrowDown className="size-3.5" aria-hidden /> : <ArrowUp className="size-3.5" aria-hidden />}
                        {formatPercent(Math.abs(change))}
                      </span>
                    )}
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
