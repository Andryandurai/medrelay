// ForecastChart: the medicine-detail forecast (plan 8.1/8.3), two stacked panels that share one unit each
// (no dual axis): 1) daily demand: history bars (issued; stockout days in the critical colour) + forecast P50 line
// with a shaded P10-P90 band + "today" line; 2) projected stock on hand: P50 line + P10-P90 band falling to a
// "stockout" marker at the P50 stockout date, incoming shipment markers, "today" line.
// Props: data: ForecastOut (GET /forecasts/{f}/{m}), className. The figure carries an aria-label text summary.
import { useMemo, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Area,
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { ForecastOut } from '@/api/types'
import { formatDate, formatNumber, formatShortDate } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { buildDemandRows, buildStockRows, chartStats, stockoutDateP50 } from './forecastData'
import { useChartColors } from './useChartColors'

function fmtVal(v: unknown): string {
  if (Array.isArray(v)) return `${formatNumber(Number(v[0]), 1)}–${formatNumber(Number(v[1]), 1)}`
  if (typeof v === 'number') return formatNumber(v, 1)
  return v === null || v === undefined ? '—' : String(v)
}

function LegendItem({ swatch, label }: { swatch: ReactNode; label: string }) {
  return (
    <li className="inline-flex items-center gap-1.5">
      {swatch}
      <span>{label}</span>
    </li>
  )
}

function ensureRow<T extends { date: string }>(rows: T[], date: string | null | undefined, make: (d: string) => T): T[] {
  if (!date || rows.some((r) => r.date === date)) return rows
  return [...rows, make(date)].sort((a, b) => a.date.localeCompare(b.date))
}

export function ForecastChart({ data, className }: { data: ForecastOut; className?: string }) {
  const { t, i18n } = useTranslation()
  const c = useChartColors()
  const lang = i18n.language
  const animate = !prefersReducedMotion()
  const today = data.sim_date
  const stockoutDate = stockoutDateP50(data)

  const demand = useMemo(
    () => ensureRow(buildDemandRows(data), today, (d) => ({ date: d, issued: null, stockout: false, p50: null, band: null })),
    [data, today],
  )
  const stock = useMemo(() => {
    let rows = buildStockRows(data)
    rows = ensureRow(rows, today, (d) => ({ date: d, stockP50: null, stockBand: null, incoming: null }))
    rows = ensureRow(rows, stockoutDate, (d) => ({ date: d, stockP50: null, stockBand: null, incoming: null }))
    return rows
  }, [data, today, stockoutDate])

  const stats = chartStats(data)
  const summary = t('forecast.chartSummary', {
    histDays: stats.histDays,
    avgIssued: formatNumber(stats.avgIssued, 1),
    stockoutDays: stats.stockoutDays,
    avgForecast: formatNumber(stats.avgForecast, 1),
    stockoutText: stats.stockoutDate
      ? t('forecast.chartStockoutAt', { date: formatDate(stats.stockoutDate, lang) })
      : t('forecast.chartNoStockout'),
    incomingText: stats.incomingCount
      ? t('forecast.chartIncoming', { count: stats.incomingCount })
      : t('forecast.chartNoIncoming'),
  })

  const axisTick = { fill: c.subtle, fontSize: 11 }
  const tooltipStyle = {
    background: c.surface,
    border: `1px solid ${c.line}`,
    borderRadius: 8,
    fontSize: 12,
    color: c.ink,
  }
  const xTick = (d: string) => formatShortDate(d, lang)
  const todayLabel = { value: t('forecast.today'), position: 'insideTopLeft' as const, fill: c.muted, fontSize: 11 }

  return (
    <figure className={cn('space-y-4', className)} role="group" aria-label={summary}>
      <figcaption className="sr-only">{summary}</figcaption>

      {/* Panel 1: demand */}
      <div aria-hidden>
        <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h3 className="text-sm font-semibold">{t('forecast.demandTitle')}</h3>
          <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
            <LegendItem swatch={<span className="size-2.5 rounded-sm" style={{ background: c.subtle }} />} label={t('forecast.issued')} />
            <LegendItem swatch={<span className="size-2.5 rounded-sm" style={{ background: c.critical }} />} label={t('forecast.stockoutDay')} />
            <LegendItem swatch={<span className="h-0.5 w-4 rounded" style={{ background: c.brand }} />} label={t('forecast.forecastP50')} />
            <LegendItem
              swatch={<span className="h-2.5 w-4 rounded-sm" style={{ background: c.brand, opacity: 0.18 }} />}
              label={t('forecast.band')}
            />
          </ul>
        </div>
        <div className="h-60 w-full">
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={demand} margin={{ top: 12, right: 12, bottom: 0, left: 0 }} barCategoryGap={1}>
              <CartesianGrid stroke={c.line} strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="date" tickFormatter={xTick} tick={axisTick} minTickGap={28} tickLine={false} axisLine={{ stroke: c.line }} />
              <YAxis
                tick={axisTick}
                width={44}
                tickLine={false}
                axisLine={false}
                allowDecimals={false}
                label={{ value: t('forecast.unitsPerDay'), angle: -90, position: 'insideLeft', fill: c.subtle, fontSize: 11, dy: 40 }}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelStyle={{ color: c.ink, fontWeight: 600 }}
                labelFormatter={(d) => formatDate(String(d), lang)}
                formatter={(v, name) => [fmtVal(v), name]}
                cursor={{ fill: c.line, opacity: 0.4 }}
              />
              <Area
                type="monotone"
                dataKey="band"
                name={t('forecast.band')}
                stroke="none"
                fill={c.brand}
                fillOpacity={0.18}
                isAnimationActive={animate}
                animationDuration={250}
                connectNulls={false}
              />
              <Bar dataKey="issued" name={t('forecast.issued')} radius={[2, 2, 0, 0]} isAnimationActive={false}>
                {demand.map((r) => (
                  <Cell key={r.date} fill={r.stockout ? c.critical : c.subtle} fillOpacity={r.stockout ? 1 : 0.55} />
                ))}
              </Bar>
              <Line
                type="monotone"
                dataKey="p50"
                name={t('forecast.forecastP50')}
                stroke={c.brand}
                strokeWidth={2}
                dot={false}
                isAnimationActive={animate}
                animationDuration={250}
              />
              <ReferenceLine x={today} stroke={c.muted} strokeDasharray="4 3" label={todayLabel} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Panel 2: projected stock */}
      <div aria-hidden>
        <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h3 className="text-sm font-semibold">{t('forecast.stockTitle')}</h3>
          <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
            <LegendItem swatch={<span className="h-0.5 w-4 rounded" style={{ background: c.ink }} />} label={t('forecast.stockP50')} />
            <LegendItem
              swatch={<span className="h-2.5 w-4 rounded-sm" style={{ background: c.ink, opacity: 0.14 }} />}
              label={t('forecast.band')}
            />
            <LegendItem
              swatch={<span className="h-3 w-0.5 rounded" style={{ background: c.brand }} />}
              label={t('forecast.incoming')}
            />
            {stockoutDate && (
              <LegendItem
                swatch={<span className="size-2.5 rounded-full" style={{ background: c.critical }} />}
                label={t('forecast.stockoutP50')}
              />
            )}
          </ul>
        </div>
        <div className="h-52 w-full">
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={stock} margin={{ top: 16, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={c.line} strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="date" tickFormatter={xTick} tick={axisTick} minTickGap={28} tickLine={false} axisLine={{ stroke: c.line }} />
              <YAxis
                tick={axisTick}
                width={44}
                tickLine={false}
                axisLine={false}
                allowDecimals={false}
                domain={[0, 'auto']}
                label={{ value: t('forecast.units'), angle: -90, position: 'insideLeft', fill: c.subtle, fontSize: 11, dy: 20 }}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelStyle={{ color: c.ink, fontWeight: 600 }}
                labelFormatter={(d) => formatDate(String(d), lang)}
                formatter={(v, name) => [fmtVal(v), name]}
              />
              <Area
                type="monotone"
                dataKey="stockBand"
                name={t('forecast.band')}
                stroke="none"
                fill={c.ink}
                fillOpacity={0.12}
                isAnimationActive={animate}
                animationDuration={250}
              />
              <Line
                type="monotone"
                dataKey="stockP50"
                name={t('forecast.stockP50')}
                stroke={c.ink}
                strokeWidth={2}
                dot={false}
                connectNulls
                isAnimationActive={animate}
                animationDuration={250}
              />
              <ReferenceLine y={0} stroke={c.line} />
              <ReferenceLine x={today} stroke={c.muted} strokeDasharray="4 3" />
              {(data.incoming ?? []).map((inc, i) => (
                <ReferenceLine
                  key={`inc-${inc.date}-${i}`}
                  x={inc.date}
                  stroke={c.brand}
                  strokeWidth={2}
                  label={{
                    value: t('forecast.incomingShort', { qty: formatNumber(inc.qty) }),
                    position: 'top',
                    fill: c.ink,
                    fontSize: 11,
                  }}
                />
              ))}
              {stockoutDate && (
                <ReferenceLine
                  x={stockoutDate}
                  stroke={c.critical}
                  strokeDasharray="2 3"
                  label={{ value: t('forecast.stockout'), position: 'insideTopLeft', fill: c.critical, fontSize: 11, fontWeight: 600 }}
                />
              )}
              {stockoutDate && <ReferenceDot x={stockoutDate} y={0} r={6} fill={c.critical} stroke={c.surface} strokeWidth={2} />}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </figure>
  )
}

export default ForecastChart
