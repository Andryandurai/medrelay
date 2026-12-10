// UncertaintyPanel (Impact page): "Is the difference real?" Paired comparison of MedRelay minus each
// baseline (static max-min first: the strong baseline) over the R demand replications (common random numbers):
// mean difference, 95% CI of the mean, the 90% replication range (p05..p95), the paired win share and the exact
// sign-test p, per KPI (paired['MEDRELAY_vs_*']). While only the single replay is in, it says the intervals are
// being computed (pending) instead of showing invented ranges. Carries data-tour 'tour-impact-uncertainty'.
// Props: data (ImpactOut), pending (boolean: the 20-replication run is still computing).
import { useTranslation } from 'react-i18next'
import { Hourglass } from 'lucide-react'
import type { ImpactOut } from '@/api/types'
import { TOUR_IDS } from '@/components/tour/steps'
import { cn } from '@/lib/utils'
import { signedKpi } from './ImpactHeadline'
import { pairedFor, replicationCount, type KpiKey } from './kpis'

const KPIS: KpiKey[] = ['stockout_days', 'unmet_units', 'units_expired', 'value_wasted_inr', 'transport_cost_inr']
const BASELINES = ['STATIC_MAXMIN', 'REACTIVE'] as const

/** A p-value with 3 decimals (scientific below 0.001); a dash when missing. */
function pValue3dp(p: number | null | undefined) {
  if (typeof p !== 'number' || !Number.isFinite(p)) return '—'
  return p < 0.001 ? p.toExponential(1) : p.toFixed(3)
}

export function UncertaintyPanel({ data, pending }: { data: ImpactOut; pending: boolean }) {
  const { t } = useTranslation()
  const n = replicationCount(data)
  return (
    <div data-tour={TOUR_IDS.impactUncertainty} className="space-y-4">
      {n < 2 ? (
        <p
          className="flex items-center gap-2 rounded-lg border border-dashed border-line-strong px-3 py-3 text-sm text-muted"
          role="status"
        >
          {pending && <Hourglass className="size-4" aria-hidden />}
          {t('impact.unc.pending')}
        </p>
      ) : (
        BASELINES.map((b) => (
          <div key={b} className="space-y-1.5">
            <h3 className={cn('text-sm font-semibold', b === 'STATIC_MAXMIN' && 'text-ink')}>
              {t(`impact.unc.vs.${b}`)}
            </h3>
            <div className="relative overflow-x-auto rounded-lg border border-line">
              <table className="w-full text-sm">
                <caption className="sr-only">{t(`impact.unc.vs.${b}`)}</caption>
                <thead className="bg-surface-2/70 text-xs text-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2 text-left font-semibold">
                      {t('impact.unc.measure')}
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      {t('impact.unc.diff')}
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      {t('impact.unc.ci')}
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      {t('impact.unc.range')}
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      {t('impact.unc.wins')}
                    </th>
                    <th scope="col" className="px-3 py-2 text-right font-semibold">
                      {t('impact.unc.sign')}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {KPIS.map((k) => {
                    const p = pairedFor(data, k, b)
                    if (!p) return null
                    return (
                      <tr key={k} className="border-t border-line">
                        <th scope="row" className="px-3 py-2 text-left font-medium">
                          {t(`impact.kpi.${k}`)}
                        </th>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums">{signedKpi(k, p.diff_mean)}</td>
                        <td className="px-3 py-2 text-right tabular-nums text-muted">
                          {Number.isFinite(p.ci95_low) && Number.isFinite(p.ci95_high)
                            ? `${signedKpi(k, p.ci95_low)} … ${signedKpi(k, p.ci95_high)}`
                            : '—'}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-muted">
                          {signedKpi(k, p.p05)} … {signedKpi(k, p.p95)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {p.win_share === null ? '—' : t('impact.unc.winsOf', { w: Math.round(p.win_share * n), n })}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-muted">{pValue3dp(p.sign_test_p)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))
      )}
    </div>
  )
}
