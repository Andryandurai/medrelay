// ForecastChart: the medicine-detail forecast, two stacked panels that share one unit each
// (no dual axis): 1) daily demand: history bars (issued; stockout days in the critical colour) + forecast P50 line
// with a shaded P10-P90 band + "today" line; 2) projected stock on hand: P50 line + P10-P90 band falling to a
// "stockout" marker at the P50 stockout date, incoming shipment markers, "today" line.
// Props: data: ForecastOut (GET /forecasts/{f}/{m}), className. The figure carries an aria-label text summary.
// The stock panel shades the gap between the P50 stockout and the next delivery ("No stock for about N
// days", N = API dates diffed) behind the lines; gridlines are solid hairlines so only Today / Stockout are dashed;
// the demand panel opens on the last 6 weeks of history (segmented control: 6 weeks / all history).
import { useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Area,
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ReferenceArea,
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
import { addDaysIso, diffDaysIso } from './dates'
import { buildDemandRows, buildStockRows, chartStats, stockoutDateP50 } from './forecastData'
import { useChartColors } from './useChartColors'

/** History window of the demand panel. */
export type DemandRange = '6w' | 'all'
const SIX_WEEKS = 42

/**
 * The shaded "no stock" gap on the stock panel: from the P50 stockout to the first incoming delivery after it
 * (`days` = whole days between them), else to the last projected date (`days` = null: open-ended).
 */
export function stockGap(
  stockoutDate: string | null,
  incoming: { date: string }[] | null | undefined,
  lastDate: string | null | undefined,
): { x1: string; x2: string; days: number | null } | null {
  if (!stockoutDate) return null
  const next = [...(incoming ?? [])]
    .map((i) => i.date)
    .filter((d) => d > stockoutDate)
    .sort()[0]
  if (next) return { x1: stockoutDate, x2: next, days: diffDaysIso(stockoutDate, next) }
  if (lastDate && lastDate > stockoutDate) return { x1: stockoutDate, x2: lastDate, days: null }
  return null
}

function RangeToggle({ value, onChange }: { value: DemandRange; onChange: (v: DemandRange) => void }) {
  const { t } = useTranslation()
  const opts: [DemandRange, string][] = [
    ['6w', t('forecast.window6w')],
    ['all', t('forecast.windowAll')],
  ]
  return (
    <div
      role="group"
      aria-label={t('forecast.window')}
      className="inline-flex items-center gap-0.5 rounded-lg border border-line p-0.5"
    >
      {opts.map(([k, label]) => (
        <button
          key={k}
          type="button"
          aria-pressed={value === k}
          onClick={() => onChange(k)}
          className={cn(
            'min-h-9 rounded-md px-2.5 text-xs font-semibold transition-colors duration-150 pointer-coarse:min-h-11',
            value === k ? 'bg-surface-2 text-ink ring-1 ring-line-strong ring-inset' : 'text-muted hover:text-ink',
          )}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

/** Rough rendered width of an 11 px semibold label (Latin ~6.3 px per character, Tamil and other scripts wider). */
function approxWidth(text: string): number {
  let w = 0
  for (const ch of text) w += ch.charCodeAt(0) > 0x2000 ? 8 : 6.3
  return w
}

/** Greedy word wrap of `text` into lines that fit `maxWidth` (px, estimated). */
export function wrapLabel(text: string, maxWidth: number): string[] {
  const lines: string[] = []
  let cur = ''
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = cur ? `${cur} ${word}` : word
    if (cur && approxWidth(next) > maxWidth) {
      lines.push(cur)
      cur = word
    } else {
      cur = next
    }
  }
  if (cur) lines.push(cur)
  return lines
}

/**
 * The gap band's label, centred in the band and wrapped to its width (Recharts clones this element with the band's
 * viewBox), so it does not run across the Stockout and delivery lines on either side.
 */
function GapLabel({
  viewBox,
  text,
  fill,
}: {
  viewBox?: { x?: number; y?: number; width?: number; height?: number }
  text: string
  fill: string
}) {
  if (!viewBox || viewBox.x === undefined || viewBox.y === undefined) return null
  const { x, y, width = 0, height = 0 } = viewBox
  const lines = wrapLabel(text, Math.max(84, width - 10))
  const lh = 14
  const cx = x + width / 2
  const top = y + height / 2 - ((lines.length - 1) * lh) / 2
  return (
    <text x={cx} y={top} textAnchor="middle" dominantBaseline="middle" fill={fill} fontSize={11} fontWeight={600}>
      {lines.map((l, i) => (
        <tspan key={i} x={cx} dy={i === 0 ? 0 : lh}>
          {l}
        </tspan>
      ))}
    </text>
  )
}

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

function ensureRow<T extends { date: string }>(
  rows: T[],
  date: string | null | undefined,
  make: (d: string) => T,
): T[] {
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
  const [range, setRange] = useState<DemandRange>('6w')

  const demand = useMemo(() => {
    const rows = ensureRow(buildDemandRows(data), today, (d) => ({
      date: d,
      issued: null,
      stockout: false,
      p50: null,
      band: null,
    }))
    if (range === 'all' || !today) return rows
    const from = addDaysIso(today, -SIX_WEEKS)
    return rows.filter((r) => r.date >= from)
  }, [data, today, range])
  const stock = useMemo(() => {
    let rows = buildStockRows(data)
    rows = ensureRow(rows, today, (d) => ({ date: d, stockP50: null, stockBand: null, incoming: null }))
    rows = ensureRow(rows, stockoutDate, (d) => ({ date: d, stockP50: null, stockBand: null, incoming: null }))
    return rows
  }, [data, today, stockoutDate])
  const gap = stockGap(stockoutDate, data.incoming, stock[stock.length - 1]?.date)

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
  const gapText = gap
    ? gap.days !== null
      ? t('forecast.chartGap', { count: gap.days })
      : t('forecast.chartGapOpen')
    : ''
  const fullSummary = gapText ? `${summary} ${gapText}` : summary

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
    <figure className={cn('space-y-4', className)} aria-label={fullSummary}>
      <figcaption className="sr-only">{fullSummary}</figcaption>

      {/* Panel 1: demand (the chart is aria-hidden: the figure's summary speaks for it; the range toggle stays reachable) */}
      <div>
        <div className="mb-1 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h3 className="text-sm font-semibold" aria-hidden>
              {t('forecast.demandTitle')}
            </h3>
            <RangeToggle value={range} onChange={setRange} />
          </div>
          <ul aria-hidden className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
            <LegendItem
              swatch={<span className="size-2.5 rounded-sm" style={{ background: c.subtle }} />}
              label={t('forecast.issued')}
            />
            <LegendItem
              swatch={<span className="size-2.5 rounded-sm" style={{ background: c.critical }} />}
              label={t('forecast.stockoutDay')}
            />
            <LegendItem
              swatch={<span className="h-0.5 w-4 rounded" style={{ background: c.brand }} />}
              label={t('forecast.forecastP50')}
            />
            <LegendItem
              swatch={<span className="h-2.5 w-4 rounded-sm" style={{ background: c.brand, opacity: 0.18 }} />}
              label={t('forecast.band')}
            />
          </ul>
        </div>
        <div className="h-60 w-full" aria-hidden>
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart
              accessibilityLayer={false}
              data={demand}
              margin={{ top: 12, right: 12, bottom: 0, left: 0 }}
              barCategoryGap={1}
            >
              <CartesianGrid stroke={c.line} vertical={false} />
              <XAxis
                dataKey="date"
                tickFormatter={xTick}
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
                  <Cell key={r.date} fill={r.stockout ? c.critical : c.subtle} fillOpacity={r.stockout ? 1 : 0.4} />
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
            <LegendItem
              swatch={<span className="h-0.5 w-4 rounded" style={{ background: c.ink }} />}
              label={t('forecast.stockP50')}
            />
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
            <ComposedChart accessibilityLayer={false} data={stock} margin={{ top: 16, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke={c.line} vertical={false} />
              <XAxis
                dataKey="date"
                tickFormatter={xTick}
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
                  value: t('forecast.units'),
                  angle: -90,
                  position: 'insideLeft',
                  fill: c.subtle,
                  fontSize: 11,
                  dy: 20,
                }}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelStyle={{ color: c.ink, fontWeight: 600 }}
                labelFormatter={(d) => formatDate(String(d), lang)}
                formatter={(v, name) => [fmtVal(v), name]}
              />
              {gap && (
                <ReferenceArea
                  x1={gap.x1}
                  x2={gap.x2}
                  fill={c.critical}
                  fillOpacity={0.08}
                  stroke="none"
                  ifOverflow="extendDomain"
                  label={
                    <GapLabel
                      text={gap.days !== null ? t('forecast.gap', { count: gap.days }) : t('forecast.gapOpen')}
                      fill={c.criticalFg}
                    />
                  }
                />
              )}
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
                  label={{
                    value: t('forecast.stockout'),
                    position: 'insideTopLeft',
                    fill: c.critical,
                    fontSize: 11,
                    fontWeight: 600,
                  }}
                />
              )}
              {stockoutDate && (
                <ReferenceDot x={stockoutDate} y={0} r={6} fill={c.critical} stroke={c.surface} strokeWidth={2} />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </figure>
  )
}

export default ForecastChart
