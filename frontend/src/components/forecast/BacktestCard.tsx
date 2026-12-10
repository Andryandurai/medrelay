// BacktestCard (medicine detail): how well the selected forecast model did on its rolling-origin backtest
// (GET /models/backtest/{facility}/{medicine}). Shows the selected model and demand class, fold metrics (mean
// pinball and P10/P90 coverage before → after calibration, CRPS, MASE, WAPE, value added vs seasonal naive), the
// fold chart (BacktestFoldsChart: actual vs calibrated band vs naive), the Diebold–Mariano badge vs naive (labelled
// indicative), a compact candidate scoreboard with the selected model
// highlighted and the class gate, the 5% margin rule with best_unconstrained, the honest network-level note that
// per-series selection ties the class rule, and a link to the Models backtest viewer for this series.
// Props: facilityId, medicineId, className. Renders a SectionCard with data-tour="tour-forecast-backtest".
// Every number comes from the API; no motion.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, CircleCheck, CircleSlash, FlaskConical, Info, Target } from 'lucide-react'
import { useModelBacktest } from '@/api/hooks'
import { isApiError } from '@/api/client'
import type { BacktestOut } from '@/api/types'
import { SectionCard } from '@/components/SectionCard'
import { TOUR_IDS } from '@/components/tour/steps'
import { Badge } from '@/components/ui/badge'
import { buttonClasses } from '@/components/ui/button'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber, formatPercent, formatSignedPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { BacktestFoldsChart } from './BacktestFoldsChart'
import './backtestStrings'

/** The Models page backtest viewer, pre-selected on this series. */
export function backtestViewerHref(facilityId: number, medicineId: number): string {
  return `/models?facility_id=${facilityId}&medicine_id=${medicineId}#backtest`
}

function isBacktest(d: unknown): d is BacktestOut {
  const o = d as BacktestOut | null
  return !!o && typeof o === 'object' && !!o.metrics && Array.isArray(o.candidates)
}

function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-subtle" title={hint}>
        {label}
      </dt>
      <dd className="mt-0.5 text-sm font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

export function BacktestCard({
  facilityId,
  medicineId,
  className,
}: {
  facilityId: number
  medicineId: number
  className?: string
}) {
  const { t } = useTranslation()
  const q = useModelBacktest(facilityId, medicineId)
  const b = isBacktest(q.data) ? q.data : undefined
  const missing = q.isError && isApiError(q.error) && (q.error.status === 404 || q.error.status === 409)

  const folds = b?.folds?.length ?? 0
  const description = b ? t('fcBacktest.description', { folds, h: b.horizon_days, n: b.n_points }) : undefined
  const m = b?.metrics
  const before = b?.before_calibration
  const ba = (
    x: number | null | undefined,
    y: number | null | undefined,
    f: (v: number | null | undefined) => string,
  ) =>
    typeof x === 'number' && typeof y === 'number' && x !== y
      ? t('fcBacktest.beforeAfter', { before: f(x), after: f(y) })
      : f(y)
  const pct1 = (v: number | null | undefined) => formatPercent(v ?? null, 1)
  // Fixed three decimals so the scoreboard column lines up (0.150, not 0.15).
  const num3 = (v: number | null | undefined) => (typeof v === 'number' && Number.isFinite(v) ? v.toFixed(3) : '—')

  const p = b?.dm_vs_naive?.p_value
  const sig = typeof p === 'number' && p < 0.05
  const cls = b?.demand_class ?? ''
  const best = b ? b.candidates.find((c) => c.model === b.best_unconstrained) : undefined
  const ranked = b ? [...b.candidates].sort((x, y) => x.rank - y.rank) : []

  return (
    <SectionCard
      tourId={TOUR_IDS.forecastBacktest}
      title={t('fcBacktest.title')}
      icon={Target}
      description={description}
      className={className}
      actions={
        <Link
          to={backtestViewerHref(facilityId, medicineId)}
          className={buttonClasses('ghost', 'sm', 'text-brand-ink')}
        >
          {t('fcBacktest.openViewer')}
          <ArrowRight className="size-4" aria-hidden />
        </Link>
      }
    >
      {q.isLoading ? (
        <SkeletonText lines={6} />
      ) : missing || (!q.isError && !b) ? (
        <EmptyState compact icon={FlaskConical} title={t('fcBacktest.noData')} />
      ) : q.isError || !b || !m ? (
        <ErrorState compact error={q.error} title={t('fcBacktest.error')} onRetry={() => q.refetch()} />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted">{t('fcBacktest.selected')}:</span>
            <span className="font-semibold">{b.selected_model_name}</span>
            <Badge tone="outline">
              {t('fcBacktest.demandClass')}: {cls}
            </Badge>
          </div>

          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
            <Stat
              label={t('fcBacktest.pinball')}
              hint={t('fcBacktest.pinballHint')}
              value={ba(before?.pinball_mean, m.pinball_mean, num3)}
            />
            <Stat
              label={t('fcBacktest.p90cov')}
              hint={t('fcBacktest.covHint')}
              value={ba(before?.coverage_p90, m.coverage_p90, pct1)}
            />
            <Stat
              label={t('fcBacktest.p10cov')}
              hint={t('fcBacktest.covHint')}
              value={ba(before?.coverage_p10, m.coverage_p10, pct1)}
            />
            <Stat
              label={t('fcBacktest.fva')}
              hint={t('fcBacktest.fvaHint')}
              value={formatSignedPercent(m.fva_pct, 1)}
            />
            <Stat label={t('fcBacktest.crps')} hint={t('fcBacktest.crpsHint')} value={num3(m.crps)} />
            <Stat label={t('fcBacktest.mase')} hint={t('fcBacktest.maseHint')} value={formatNumber(m.mase, 2)} />
            <Stat label={t('fcBacktest.wape')} value={formatPercent(m.wape, 1)} />
          </dl>

          {folds > 0 && <BacktestFoldsChart folds={b.folds} />}

          {b.dm_vs_naive && typeof p === 'number' && (
            <div className="space-y-1">
              <Badge tone={sig ? 'brand' : 'neutral'} className="whitespace-normal">
                {sig ? (
                  <CircleCheck className="size-3.5" aria-hidden />
                ) : (
                  <CircleSlash className="size-3.5" aria-hidden />
                )}
                {sig
                  ? t('fcBacktest.dmSig', { p: formatNumber(p, 3) })
                  : t('fcBacktest.dmNot', { p: formatNumber(p, 3) })}
              </Badge>
              <p className="text-xs text-muted">{t('fcBacktest.dmNote', { n: b.n_points })}</p>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="mb-1 text-left text-xs font-medium text-muted">{t('fcBacktest.candidates')}</caption>
              <thead>
                <tr className="border-b border-line text-xs text-muted">
                  <th scope="col" className="py-1.5 pr-3 text-left font-medium">
                    {t('fcBacktest.colModel')}
                  </th>
                  <th scope="col" className="px-2 py-1.5 text-right font-medium">
                    {t('fcBacktest.colRank')}
                  </th>
                  <th scope="col" className="px-2 py-1.5 text-right font-medium">
                    {t('fcBacktest.colPinball')}
                  </th>
                  <th scope="col" className="px-2 py-1.5 text-right font-medium">
                    {t('fcBacktest.colP90')}
                  </th>
                  <th scope="col" className="py-1.5 pl-2 text-center font-medium">
                    {t('fcBacktest.colAllowed')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {ranked.map((c) => (
                  <tr
                    key={c.model}
                    className={cn(
                      'border-b border-line last:border-0',
                      c.selected && 'bg-brand-soft/60 font-semibold',
                      !c.eligible && 'text-muted',
                    )}
                  >
                    <th
                      scope="row"
                      className={cn('py-1.5 pr-3 text-left', c.selected ? 'font-semibold' : 'font-normal')}
                    >
                      <span className="inline-flex items-center gap-1.5">
                        {c.name}
                        {c.selected && <Badge tone="brand">{t('fcBacktest.chosen')}</Badge>}
                      </span>
                    </th>
                    <td className="px-2 py-1.5 text-right tabular-nums">{c.rank}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{num3(c.pinball_mean)}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{pct1(c.coverage_p90)}</td>
                    <td className="py-1.5 pl-2 text-center">
                      {c.eligible ? (
                        <CircleCheck
                          role="img"
                          className="mx-auto size-4 text-brand"
                          aria-label={t('fcBacktest.allowedYes', { cls })}
                        />
                      ) : (
                        <CircleSlash
                          role="img"
                          className="mx-auto size-4 text-subtle"
                          aria-label={t('fcBacktest.allowedNo', { cls })}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <ul className="space-y-1.5 text-xs text-muted">
            <li className="flex items-start gap-2">
              <Info className="mt-0.5 size-3.5 shrink-0 text-brand" aria-hidden />
              {b.best_unconstrained && b.best_unconstrained !== b.selected_model
                ? best && !best.eligible
                  ? t('fcBacktest.ruleNotAllowed', { best: best.name, cls, n: b.n_points })
                  : t('fcBacktest.ruleKept', { best: best?.name ?? b.best_unconstrained, n: b.n_points })
                : t('fcBacktest.ruleSame')}
            </li>
            <li className="flex items-start gap-2">
              <Info className="mt-0.5 size-3.5 shrink-0 text-brand" aria-hidden />
              {t('fcBacktest.p50Note')}
            </li>
            {(cls === 'INTERMITTENT' || cls === 'LUMPY') && (
              <li className="flex items-start gap-2">
                <Info className="mt-0.5 size-3.5 shrink-0 text-brand" aria-hidden />
                {t('fcBacktest.intermittentNote', { cls })}
              </li>
            )}
            <li className="flex items-start gap-2">
              <Info className="mt-0.5 size-3.5 shrink-0 text-brand" aria-hidden />
              {t('fcBacktest.honest')}
            </li>
          </ul>
        </div>
      )}
    </SectionCard>
  )
}

export default BacktestCard
