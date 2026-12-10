// BacktestViewer (Models page): pick a facility x medicine series (options come from the
// /models/metrics series list, so a pharmacist only sees their own facility) and see GET /models/backtest:
// four rolling-origin folds (actual dots, calibrated P10-P90 band, P50 line, dashed seasonal-naive line), the
// series metrics (pinball before -> after, CRPS, coverage, MASE, WAPE, FVA), the Diebold-Mariano badge
// (indicative, roughly a 10% test) and the candidate scoreboard with the selected model, the lowest-loss model
// and the 5% margin rule. Static SVG; one unit per chart (units/day).
// Props: series (ModelSeries[]), value ({facilityId, medicineId} | null), onChange(v).
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleMinus, Crown } from 'lucide-react'
import { useModelBacktest } from '@/api/hooks'
import type { BacktestFold, BacktestOut, ModelSeries } from '@/api/types'
import { isApiError } from '@/api/client'
import { Badge } from '@/components/ui/badge'
import { Select } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber, formatPercent, formatShortDate, formatSignedPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { bandPath, CHART_COLORS, isNum, linePath, niceMax, scale } from './svg'

export type SeriesKey = { facilityId: number; medicineId: number }

function FoldChart({ fold, yMax, lang }: { fold: BacktestFold; yMax: number; lang: string }) {
  const { t } = useTranslation()
  const W = 250
  const H = 140
  const m = { l: 26, r: 6, t: 8, b: 22 }
  const n = fold.dates.length
  const x = scale(0, Math.max(1, n - 1), m.l, W - m.r)
  const y = scale(0, yMax, H - m.b, m.t)
  const xs = fold.dates.map((_, i) => x(i))
  const inside = fold.actual.filter((a, i) => a >= fold.p10[i] - 1e-9 && a <= fold.p90[i] + 1e-9).length
  const from = formatShortDate(fold.dates[0], lang)
  const to = formatShortDate(fold.dates[n - 1], lang)
  return (
    <figure className="min-w-0 rounded-lg border border-line p-2.5">
      <figcaption className="mb-1 flex items-baseline justify-between gap-2 text-xs">
        <span className="font-semibold">{t('models.bt.fold', { date: formatShortDate(fold.origin, lang) })}</span>
        <span className="text-muted tabular-nums">
          {inside}/{n}
        </span>
      </figcaption>
      <p className="sr-only">{t('models.bt.foldAria', { from, to, inside, n })}</p>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" aria-hidden>
        {[0, yMax / 2, yMax].map((v, i) => (
          <g key={i}>
            <line x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} stroke={CHART_COLORS.line} />
            <text
              x={m.l - 4}
              y={y(v)}
              textAnchor="end"
              dominantBaseline="central"
              fontSize={10}
              fill={CHART_COLORS.muted}
            >
              {formatNumber(v, Number.isInteger(v) ? 0 : 1)}
            </text>
          </g>
        ))}
        <path d={bandPath(xs, fold.p10.map(y), fold.p90.map(y))} fill={CHART_COLORS.brand} fillOpacity={0.16} />
        <path
          d={linePath(fold.naive.map((v, i) => [xs[i], y(v)]))}
          fill="none"
          stroke={CHART_COLORS.muted}
          strokeWidth={1.5}
          strokeDasharray="4 3"
        />
        <path
          d={linePath(fold.p50.map((v, i) => [xs[i], y(v)]))}
          fill="none"
          stroke={CHART_COLORS.brand}
          strokeWidth={2}
        />
        {fold.actual.map((v, i) => (
          <circle key={i} cx={xs[i]} cy={y(v)} r={2.6} fill={CHART_COLORS.ink} />
        ))}
        <text x={m.l} y={H - 6} fontSize={10} fill={CHART_COLORS.muted}>
          {from}
        </text>
        <text x={W - m.r} y={H - 6} textAnchor="end" fontSize={10} fill={CHART_COLORS.muted}>
          {to}
        </text>
      </svg>
    </figure>
  )
}

function Legend() {
  const { t } = useTranslation()
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block size-2 rounded-full bg-ink" aria-hidden />
        {t('models.bt.legendActual')}
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block h-2.5 w-4 rounded-sm bg-brand/20" aria-hidden />
        {t('models.bt.legendBand')}
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block w-4 border-t-2 border-brand" aria-hidden />
        {t('models.bt.legendP50')}
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block w-4 border-t-2 border-dashed border-muted" aria-hidden />
        {t('models.bt.legendNaive')}
      </li>
      <li className="text-subtle">{t('models.bt.unitsDay')}</li>
    </ul>
  )
}

function Metric({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg bg-surface-2 px-3 py-2">
      <p className="text-xs text-muted">{label}</p>
      <p className="text-metric-sm tabular-nums">{value}</p>
      {sub && <p className="text-xs text-subtle tabular-nums">{sub}</p>}
    </div>
  )
}

function DmBadge({ dm }: { dm: BacktestOut['dm_vs_naive'] }) {
  const { t } = useTranslation()
  const p = dm?.p_value
  if (!isNum(p)) return <Badge tone="outline">{t('models.bt.dmNa')}</Badge>
  const sig = p < 0.05
  const pText = p < 0.001 ? p.toExponential(1) : formatNumber(p, 3)
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Badge tone={sig ? 'brand' : 'outline'} className="h-auto font-semibold whitespace-normal">
        {sig ? <CircleCheck className="size-3.5" aria-hidden /> : <CircleMinus className="size-3.5" aria-hidden />}
        {sig ? t('models.bt.dmSig', { p: pText }) : t('models.bt.dmNot', { p: pText })}
      </Badge>
      <span className="text-xs text-subtle">{t('models.bt.dmNote')}</span>
    </span>
  )
}

function Candidates({ bt }: { bt: BacktestOut }) {
  const { t } = useTranslation()
  const rows = [...bt.candidates].sort((a, b) => a.rank - b.rank)
  const best = rows.find((c) => c.model === bt.best_unconstrained)
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{t('models.bt.cand.title')}</h3>
      <div className="relative overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-sm">
          <caption className="sr-only">{t('models.bt.cand.title')}</caption>
          <thead className="bg-surface-2/70 text-xs text-muted">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-semibold">
                {t('models.bt.cand.model')}
              </th>
              <th scope="col" className="px-3 py-2 text-left font-semibold">
                {t('models.bt.cand.pool')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.rank')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.pinball')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.crps')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.mase')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.p10')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.bt.cand.p90')}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr
                key={c.model}
                className={cn('border-t border-line', c.selected && 'bg-brand-soft/40', !c.eligible && 'text-muted')}
              >
                <th
                  scope="row"
                  className={cn(
                    'px-3 py-2 text-left font-medium',
                    c.selected && 'shadow-[inset_3px_0_0_var(--mr-brand)]',
                  )}
                >
                  <span className="inline-flex flex-wrap items-center gap-1.5">
                    {c.name}
                    {c.selected && (
                      <Badge tone="brand" className="font-semibold">
                        <CircleCheck className="size-3.5" aria-hidden />
                        {t('models.bt.cand.selected')}
                      </Badge>
                    )}
                    {c.model === bt.best_unconstrained && (
                      <Badge tone="outline">
                        <Crown className="size-3.5" aria-hidden />
                        {t('models.bt.cand.best')}
                      </Badge>
                    )}
                  </span>
                </th>
                <td className="px-3 py-2">{c.eligible ? t('models.bt.cand.yes') : t('models.bt.cand.no')}</td>
                <td className="px-3 py-2 text-right tabular-nums">{c.rank}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(c.pinball_mean, 4)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(c.crps, 3)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(c.mase, 3)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatPercent(c.coverage_p10, 1)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatPercent(c.coverage_p90, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs leading-5 text-muted">{t('models.bt.rule')}</p>
      {best && bt.best_unconstrained !== bt.selected_model && (
        <p className="text-xs leading-5 text-muted">
          {t('models.bt.bestDiffers', { best: best.name, selected: bt.selected_model_name })}
        </p>
      )}
    </div>
  )
}

export function BacktestViewer({
  series,
  value,
  onChange,
}: {
  series: ModelSeries[]
  value: SeriesKey | null
  onChange: (v: SeriesKey) => void
}) {
  const { t, i18n } = useTranslation()
  const facilities = useMemo(() => {
    const map = new Map<number, ModelSeries['facility']>()
    for (const s of series) map.set(s.facility.id, s.facility)
    return [...map.values()].sort(
      (a, b) => (a.label ?? '~').localeCompare(b.label ?? '~') || a.name.localeCompare(b.name),
    )
  }, [series])
  const medicines = useMemo(
    () =>
      series
        .filter((s) => s.facility.id === value?.facilityId)
        .map((s) => s.medicine)
        .sort((a, b) => (a.label ?? '~').localeCompare(b.label ?? '~') || a.display_name.localeCompare(b.display_name)),
    [series, value?.facilityId],
  )
  const q = useModelBacktest(value?.facilityId, value?.medicineId)
  const bt = q.data
  const yMax = useMemo(
    () => niceMax(Math.max(1, ...(bt?.folds ?? []).flatMap((f) => [...f.actual, ...f.p90, ...f.naive]))),
    [bt],
  )
  const m = bt?.metrics
  const before = bt?.before_calibration

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="grid gap-1 text-xs font-medium text-muted">
          {t('models.bt.facility')}
          <Select
            className="w-72 max-w-full"
            value={value?.facilityId ?? ''}
            onChange={(e) => {
              const f = Number(e.target.value)
              const first =
                series.find((s) => s.facility.id === f && s.medicine.id === value?.medicineId) ??
                series.find((s) => s.facility.id === f)
              if (first) onChange({ facilityId: f, medicineId: first.medicine.id })
            }}
            options={facilities.map((f) => ({ value: f.id, label: f.label ? `${f.label} · ${f.name}` : f.name }))}
          />
        </label>
        <label className="grid gap-1 text-xs font-medium text-muted">
          {t('models.bt.medicine')}
          <Select
            className="w-80 max-w-full"
            value={value?.medicineId ?? ''}
            onChange={(e) => value && onChange({ facilityId: value.facilityId, medicineId: Number(e.target.value) })}
            options={medicines.map((md) => ({ value: md.id, label: md.display_name || md.name }))}
          />
        </label>
        {bt && (
          <p className="pb-2 text-sm text-muted">
            {t('models.bt.selected', { model: bt.selected_model_name, cls: bt.demand_class })}
          </p>
        )}
      </div>

      {!value ? (
        <EmptyState compact title={t('models.bt.empty')} />
      ) : q.isLoading ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-40 rounded-lg" />
          ))}
        </div>
      ) : q.isError ? (
        isApiError(q.error) && q.error.status === 404 ? (
          <EmptyState compact title={t('models.bt.notFound')} />
        ) : (
          <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
        )
      ) : bt ? (
        <>
          <Legend />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {bt.folds.map((f) => (
              <FoldChart key={f.origin} fold={f} yMax={yMax} lang={i18n.language} />
            ))}
          </div>
          <DmBadge dm={bt.dm_vs_naive} />
          {m && (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">
              <Metric
                label={t('models.bt.m.pinball')}
                value={formatNumber(m.pinball_mean, 4)}
                sub={
                  isNum(before?.pinball_mean)
                    ? t('models.bt.m.pinballBefore', { v: formatNumber(before?.pinball_mean, 4) })
                    : undefined
                }
              />
              <Metric label={t('models.bt.m.crps')} value={formatNumber(m.crps, 3)} />
              <Metric label={t('models.bt.m.p10')} value={formatPercent(m.coverage_p10, 1)} />
              <Metric
                label={t('models.bt.m.p90')}
                value={formatPercent(m.coverage_p90, 1)}
                sub={
                  isNum(before?.coverage_p90)
                    ? t('models.bt.m.pinballBefore', { v: formatPercent(before?.coverage_p90, 1) })
                    : undefined
                }
              />
              <Metric label={t('models.bt.m.mase')} value={formatNumber(m.mase, 3)} />
              <Metric label={t('models.bt.m.wape')} value={formatPercent(m.wape, 1)} />
              <Metric label={t('models.bt.m.fva')} value={formatSignedPercent(m.fva_pct, 1)} />
            </div>
          )}
          <Candidates bt={bt} />
        </>
      ) : null}
    </div>
  )
}
