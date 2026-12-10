// BacktestFoldsChart (medicine detail, inside BacktestCard): the rolling-origin backtest folds of the selected model
// (GET /models/backtest folds[]) on one axis in one unit (units per day): calibrated P10–P90 band, P50 line, the
// seasonal-naive forecast as a dashed line and the actual demand as dots; a thin line marks each fold origin.
// Props: folds (BacktestFold[]), className. No animation; the figure carries a text summary (aria-label).
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { BacktestFold } from '@/api/types'
import { formatDate, formatNumber, formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useChartColors } from './useChartColors'
import './backtestStrings'

type Row = {
  date: string
  actual: number | null
  band: [number, number] | null
  p50: number | null
  naive: number | null
}

export function buildFoldRows(folds: BacktestFold[] | null | undefined): Row[] {
  const rows: Row[] = []
  for (const f of folds ?? []) {
    ;(f.dates ?? []).forEach((date, i) => {
      const lo = f.p10?.[i]
      const hi = f.p90?.[i]
      rows.push({
        date,
        actual: typeof f.actual?.[i] === 'number' ? f.actual[i] : null,
        band: typeof lo === 'number' && typeof hi === 'number' ? [lo, hi] : null,
        p50: typeof f.p50?.[i] === 'number' ? f.p50[i] : null,
        naive: typeof f.naive?.[i] === 'number' ? f.naive[i] : null,
      })
    })
  }
  return rows.sort((a, b) => a.date.localeCompare(b.date))
}

function fmt(v: unknown): string {
  if (Array.isArray(v)) return `${formatNumber(Number(v[0]), 2)}–${formatNumber(Number(v[1]), 2)}`
  if (typeof v === 'number') return formatNumber(v, 2)
  return v === null || v === undefined ? '—' : String(v)
}

export function BacktestFoldsChart({ folds, className }: { folds: BacktestFold[]; className?: string }) {
  const { t, i18n } = useTranslation()
  const c = useChartColors()
  const lang = i18n.language
  const rows = useMemo(() => buildFoldRows(folds), [folds])
  if (!rows.length) return null
  const first = rows[0].date
  const last = rows[rows.length - 1].date
  const summary = t('fcBacktest.chartSummary', {
    folds: folds.length,
    from: formatDate(first, lang),
    to: formatDate(last, lang),
  })
  const axisTick = { fill: c.subtle, fontSize: 11 }

  return (
    <figure className={cn('space-y-1', className)} aria-label={summary}>
      <figcaption className="sr-only">{summary}</figcaption>
      <div aria-hidden className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-sm font-semibold">{t('fcBacktest.chartTitle')}</h3>
        <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
          <li className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-full" style={{ background: c.ink }} />
            {t('fcBacktest.actual')}
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 rounded" style={{ background: c.brand }} />
            P50
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-sm" style={{ background: c.brand, opacity: 0.18 }} />
            P10–P90
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="w-4 border-t-2 border-dashed" style={{ borderColor: c.subtle }} />
            {t('fcBacktest.naive')}
          </li>
        </ul>
      </div>
      <div className="h-44 w-full" aria-hidden>
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <ComposedChart accessibilityLayer={false} data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={c.line} vertical={false} />
            <XAxis
              dataKey="date"
              tickFormatter={(d: string) => formatShortDate(d, lang)}
              tick={axisTick}
              minTickGap={28}
              tickLine={false}
              axisLine={{ stroke: c.line }}
            />
            <YAxis
              tick={axisTick}
              width={44}
              tickLine={false}
              axisLine={false}
              allowDecimals={false}
              domain={[0, 'auto']}
              label={{
                value: t('forecast.unitsPerDay'),
                angle: -90,
                position: 'insideLeft',
                fill: c.subtle,
                fontSize: 11,
                dy: 40,
              }}
            />
            <Tooltip
              contentStyle={{
                background: c.surface,
                border: `1px solid ${c.line}`,
                borderRadius: 8,
                fontSize: 12,
                color: c.ink,
              }}
              labelStyle={{ color: c.ink, fontWeight: 600 }}
              labelFormatter={(d) => formatDate(String(d), lang)}
              formatter={(v, name) => [fmt(v), name]}
            />
            <Area
              dataKey="band"
              name="P10–P90"
              stroke="none"
              fill={c.brand}
              fillOpacity={0.18}
              isAnimationActive={false}
            />
            <Line
              dataKey="naive"
              name={t('fcBacktest.naive')}
              stroke={c.subtle}
              strokeWidth={1.5}
              strokeDasharray="4 3"
              dot={false}
              isAnimationActive={false}
            />
            <Line dataKey="p50" name="P50" stroke={c.brand} strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line
              dataKey="actual"
              name={t('fcBacktest.actual')}
              stroke="none"
              dot={{ r: 2.5, fill: c.ink, stroke: c.ink }}
              activeDot={{ r: 4 }}
              isAnimationActive={false}
            />
            {folds.slice(1).map((f) => (
              <ReferenceLine key={f.origin} x={f.origin} stroke={c.line} strokeWidth={2} />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}
