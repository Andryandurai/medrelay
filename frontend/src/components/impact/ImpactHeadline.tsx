// ImpactHeadline (UI-POLISH D1): the Impact result at a glance, above 'Policy comparison'. Three tiles
// (stock-out days, unmet units, value wasted), each the MedRelay change vs the reactive policy, computed only from
// the POST /sim/impact result (changeVsReactive). The percentage counts up (900 ms, staggered 160 ms; instant
// under reduced motion); the animated span is aria-hidden and each tile has one sr-only sentence. Honesty rules:
// a worse result shows ArrowUp in muted text with the 'more …' wording; when reactive is 0 (no ratio) only the
// three raw values are shown (also when the change is exactly 0). Row 3 always lists all three policies, so the
// stronger baseline stays visible.
// Footer: the comparison basis (same demand, same seed) plus 'Back to Command Centre' and 'Replay the guided demo'.
// Props: data (ImpactOut).
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, LayoutDashboard, PlayCircle } from 'lucide-react'
import type { ImpactOut } from '@/api/types'
import { useCountUp } from '@/components/KpiCard'
import { Button, buttonClasses } from '@/components/ui/button'
import { useTour } from '@/stores/tour'
import { changeVsReactive, formatKpi, type KpiKey } from './kpis'

const HEADLINE_KPIS: KpiKey[] = ['stockout_days', 'unmet_units', 'value_wasted_inr']

function Tile({ kpi, data, index }: { kpi: KpiKey; data: ImpactOut; index: number }) {
  const { t } = useTranslation()
  // No ratio when reactive is 0; no 'fewer/more' claim when the values are equal.
  const raw = changeVsReactive(data.policies, kpi)
  const pct = raw === 0 ? null : raw
  const abs = pct === null ? null : Math.round(Math.abs(pct) * 100)
  const counted = useCountUp(abs, 900, 160 * index)
  const value = (key: string) => formatKpi(kpi, data.policies.find((p) => p.key === key)?.kpis[kpi])
  const baselines = t('impact.headline.baselines', {
    reactive: value('REACTIVE'),
    maxmin: value('STATIC_MAXMIN'),
    mr: value('MEDRELAY'),
  })
  const worse = pct !== null && pct > 0
  const what = pct === null ? t(`impact.kpi.${kpi}`) : t(`impact.headline.${worse ? 'more' : 'fewer'}.${kpi}`)
  const Arrow = worse ? ArrowUp : ArrowDown
  return (
    <div
      className="animate-slide-up sm:px-5 sm:first:pl-0"
      style={{ animationDelay: `${index * 80}ms` }}
    >
      <p className="sr-only">
        {abs !== null ? `${abs}% ` : ''}
        {what}. {baselines}
      </p>
      <div aria-hidden>
        {abs !== null && (
          <p className="flex items-center gap-1.5">
            <Arrow className={worse ? 'size-6 text-muted' : 'size-6 text-brand-ink'} aria-hidden />
            <span className="text-metric-xl text-ink tabular-nums">{Math.round(counted ?? 0)}%</span>
          </p>
        )}
        <p className="mt-1 text-sm font-medium text-ink">{what}</p>
        <p className="mt-0.5 text-xs text-muted tabular-nums">{baselines}</p>
      </div>
    </div>
  )
}

export function ImpactHeadline({ data }: { data: ImpactOut }) {
  const { t } = useTranslation()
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
      <div className="mt-5 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line pt-3">
        <p className="text-xs text-subtle tabular-nums">{t('impact.headline.basis', { seed: data.seed })}</p>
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
