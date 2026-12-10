// ImpactHeadline (UI-POLISH D1, depth/impact): the Impact result at a glance, honest about BOTH baselines.
// Three tiles (stock-out days, unmet units, value wasted). Each states MedRelay's change vs static max-min (the
// strong baseline) as the big number, then the change vs reactive ordering (the weak baseline), then, when the
// 20-replication result is in, the paired difference vs static max-min with its 90% replication range and the
// paired win share, then all three policy values. Values are means over the replications when R > 1, else the
// single replay (kpiValue). The big percentage counts up (900 ms, staggered 160 ms; instant under reduced motion);
// the animated block is aria-hidden and each tile has one sr-only sentence. Honesty rules: a worse result shows
// ArrowUp in muted text with the 'more …' wording; a zero baseline or an exact tie shows no ratio. Under the tiles,
// the price of the gain (CostLine: transport spend vs both baselines, INR per stock-out day avoided).
// Footer: the comparison basis (same demand, same seed, replications) plus 'Back to Command Centre' and
// 'Replay the guided demo'. Props: data (ImpactOut).
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, LayoutDashboard, PlayCircle } from 'lucide-react'
import type { ImpactOut } from '@/api/types'
import { useCountUp } from '@/components/KpiCard'
import { Button, buttonClasses } from '@/components/ui/button'
import { formatINR, formatNumber } from '@/lib/format'
import { useTour } from '@/stores/tour'
import { changeVs, formatKpi, kpiValue, pairedFor, replicationCount, type KpiKey } from './kpis'

const HEADLINE_KPIS: KpiKey[] = ['stockout_days', 'unmet_units', 'value_wasted_inr']

/** Signed KPI value with a true minus sign: -18.25 -> "−18.25" (formatted like the KPI). */
export function signedKpi(kpi: KpiKey, v: number): string {
  const s = formatKpi(kpi, Math.abs(v))
  return `${v > 0 ? '+' : v < 0 ? '−' : ''}${s}`
}

function Tile({ kpi, data, index }: { kpi: KpiKey; data: ImpactOut; index: number }) {
  const { t } = useTranslation()
  const strongRaw = changeVs(data, kpi, 'STATIC_MAXMIN')
  const weakRaw = changeVs(data, kpi, 'REACTIVE')
  const strong = strongRaw === 0 ? null : strongRaw
  const abs = strong === null ? null : Math.round(Math.abs(strong) * 100)
  const counted = useCountUp(abs, 900, 160 * index)
  const value = (key: string) => formatKpi(kpi, kpiValue(data, key, kpi))
  const baselines = t('impact.headline.baselines', {
    reactive: value('REACTIVE'),
    maxmin: value('STATIC_MAXMIN'),
    mr: value('MEDRELAY'),
  })
  const worse = strong !== null && strong > 0
  const what = strong === null ? t(`impact.kpi.${kpi}`) : t(`impact.headline.${worse ? 'more' : 'fewer'}.${kpi}`)
  const fewerKey = kpi === 'value_wasted_inr' ? 'changeLess' : 'changeFewer'
  const weakText =
    weakRaw === null || weakRaw === 0
      ? t('impact.headline.changeSame')
      : t(`impact.headline.${weakRaw > 0 ? 'changeMore' : fewerKey}`, { pct: Math.round(Math.abs(weakRaw) * 100) })
  const weak = t('impact.headline.weak', { change: weakText })
  const p = pairedFor(data, kpi, 'STATIC_MAXMIN')
  const n = replicationCount(data)
  const paired =
    p && typeof p.diff_mean === 'number'
      ? t('impact.headline.paired', {
          diff: signedKpi(kpi, p.diff_mean),
          lo: signedKpi(kpi, p.p05),
          hi: signedKpi(kpi, p.p95),
          wins: formatNumber(Math.round((p.win_share ?? 0) * n)),
          n,
        })
      : null
  const Arrow = worse ? ArrowUp : ArrowDown
  const strongSentence = abs !== null ? `${abs}% ${what} ${t('impact.headline.strong')}` : what
  return (
    <div className="animate-slide-up sm:px-5 sm:first:pl-0" style={{ animationDelay: `${index * 80}ms` }}>
      <p className="sr-only">
        {strongSentence}. {weak}. {paired ? `${paired}. ` : ''}
        {baselines}
      </p>
      <div aria-hidden>
        {abs !== null && (
          <p className="flex items-center gap-1.5">
            <Arrow className={worse ? 'size-6 text-muted' : 'size-6 text-brand-ink'} aria-hidden />
            <span className="text-metric-xl text-ink tabular-nums">{Math.round(counted ?? 0)}%</span>
          </p>
        )}
        <p className="mt-1 text-sm font-medium text-ink">
          {what}
          {abs !== null && <span className="font-normal text-muted"> {t('impact.headline.strong')}</span>}
        </p>
        <p className="mt-1 text-xs text-muted">{weak}</p>
        {paired && <p className="mt-1 text-xs text-muted tabular-nums">{paired}</p>}
        <p className="mt-1.5 text-xs text-subtle tabular-nums">{baselines}</p>
      </div>
    </div>
  )
}

/** The price of the gain, next to the gain (honesty review): MedRelay's transport spend vs both baselines and, when
 * the API gives it, INR per stock-out day avoided vs static max-min. All values from the API. */
function CostLine({ data }: { data: ImpactOut }) {
  const { t } = useTranslation()
  const transport = (key: string) => formatKpi('transport_cost_inr', kpiValue(data, key, 'transport_cost_inr'))
  const per = data.cost_effectiveness?.MEDRELAY_vs_STATIC_MAXMIN?.inr_per_stockout_day_avoided?.estimate
  return (
    <p className="mt-4 text-sm text-muted tabular-nums">
      {t('impact.headline.cost', {
        transport: transport('MEDRELAY'),
        maxmin: transport('STATIC_MAXMIN'),
        reactive: transport('REACTIVE'),
        per: typeof per === 'number' && Number.isFinite(per) ? t('impact.headline.costPer', { v: formatINR(per) }) : '',
      })}
    </p>
  )
}

export function ImpactHeadline({ data }: { data: ImpactOut }) {
  const { t } = useTranslation()
  const n = replicationCount(data)
  return (
    <section
      data-tour="impact-headline"
      aria-labelledby="impact-headline-title"
      className="rounded-xl border border-line bg-surface p-5 shadow-card"
    >
      <h2 id="impact-headline-title" className="text-xl font-semibold">
        {t('impact.headline.title', { days: data.days })}
      </h2>
      <div className="mt-4 grid grid-cols-1 gap-y-5 sm:grid-cols-3 sm:divide-x sm:divide-line">
        {HEADLINE_KPIS.map((k, i) => (
          <Tile key={k} kpi={k} data={data} index={i} />
        ))}
      </div>
      <CostLine data={data} />
      <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line pt-3">
        <p className="text-xs text-subtle tabular-nums">
          {t('impact.headline.basis', { seed: data.seed })}
          {n > 1 && ` · ${t('impact.headline.basisReps', { n })}`}
        </p>
        <div className="flex flex-wrap gap-2">
          <Link to="/" className={buttonClasses('ghost', 'md')}>
            <LayoutDashboard className="size-4" aria-hidden />
            {t('impact.headline.backHome')}
          </Link>
          <Button variant="ghost" onClick={() => useTour.getState().start()}>
            <PlayCircle className="size-4" aria-hidden />
            {t('impact.headline.replay')}
          </Button>
        </div>
      </div>
    </section>
  )
}
