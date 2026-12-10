// WhatIfStockChart: projected stock on hand for today's baseline and the what-if scenario (GET /whatif/risk
// baseline.projected_stock / scenario.projected_stock), overlaid on one axis in one unit (units on hand):
// baseline = grey P10–P90 band + dashed P50; scenario = teal band + solid P50; an added delivery is a teal line.
// Props: data (WhatIfOut), unitLabel (y-axis title), className. No animation: the chart redraws as inputs move,
// so it never animates (reduced-motion safe by construction). The figure carries a text summary (aria-label).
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
import type { WhatIfOut } from '@/api/types'
import { useChartColors } from '@/components/forecast/useChartColors'
import { formatDate, formatNumber, formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import './i18n'

type Row = {
  date: string
  bBand: [number, number] | null
  bP50: number | null
  sBand: [number, number] | null
  sP50: number | null
}

export function buildWhatIfRows(data: WhatIfOut): Row[] {
  const map = new Map<string, Row>()
  const get = (date: string) => {
    let r = map.get(date)
    if (!r) {
      r = { date, bBand: null, bP50: null, sBand: null, sP50: null }
      map.set(date, r)
    }
    return r
  }
  for (const p of data.baseline?.projected_stock ?? []) {
    const r = get(p.date)
    r.bBand = [p.p10, p.p90]
    r.bP50 = p.p50
  }
  for (const p of data.scenario?.projected_stock ?? []) {
    const r = get(p.date)
    r.sBand = [p.p10, p.p90]
    r.sP50 = p.p50
  }
  return [...map.values()].sort((a, b) => a.date.localeCompare(b.date))
}

function fmt(v: unknown): string {
  if (Array.isArray(v)) return `${formatNumber(Number(v[0]))}–${formatNumber(Number(v[1]))}`
  if (typeof v === 'number') return formatNumber(v)
  return v === null || v === undefined ? '—' : String(v)
}

/** Legend swatch: a faint band with its P50 line across the middle (dashed for the baseline). */
function Swatch({ color, dashed }: { color: string; dashed?: boolean }) {
  return (
    <span className="relative inline-block h-2.5 w-4">
      <span className="absolute inset-0 rounded-sm" style={{ background: color, opacity: 0.18 }} />
      <span
        className={cn('absolute inset-x-0 top-1/2 -translate-y-1/2 border-t-2', dashed && 'border-dashed')}
        style={{ borderColor: color }}
      />
    </span>
  )
}

export function WhatIfStockChart({
  data,
  unitLabel,
  className,
}: {
  data: WhatIfOut
  unitLabel: string
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const c = useChartColors()
  const lang = i18n.language
  const rows = useMemo(() => buildWhatIfRows(data), [data])
  if (!rows.length) return null

  const zero = rows.find((r) => r.sP50 !== null && r.sP50 <= 0)
  const summary = t('whatif.chartSummary', {
    b0: formatNumber(rows[0]?.bP50 ?? null),
    s0: formatNumber(rows[0]?.sP50 ?? null),
    when: zero ? t('whatif.chartOn', { date: formatDate(zero.date, lang) }) : t('whatif.chartNever'),
  })
  const delivery = data.inputs?.incoming_delta > 0 ? data.inputs.incoming_delta_date : null
  const axisTick = { fill: c.subtle, fontSize: 11 }

  return (
    <figure className={cn('space-y-1', className)} aria-label={summary}>
      <figcaption className="sr-only">{summary}</figcaption>
      <div aria-hidden className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-sm font-semibold">{t('whatif.chartTitle')}</h3>
        <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
          <li className="inline-flex items-center gap-1.5">
            <Swatch color={c.subtle} dashed />
            {t('whatif.chartBaseline')}
          </li>
          <li className="inline-flex items-center gap-1.5">
            <Swatch color={c.brand} />
            {t('whatif.chartScenario')}
          </li>
          {delivery && (
            <li className="inline-flex items-center gap-1.5">
              <span className="h-3 w-0.5 rounded" style={{ background: c.brand }} />
              {t('whatif.chartDelivery')}
            </li>
          )}
        </ul>
      </div>
      <div className="h-48 w-full" aria-hidden>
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
              label={{ value: unitLabel, angle: -90, position: 'insideLeft', fill: c.subtle, fontSize: 11, dy: 20 }}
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
              dataKey="bBand"
              name={`${t('whatif.baseline')} P10–P90`}
              stroke="none"
              fill={c.subtle}
              fillOpacity={0.15}
              isAnimationActive={false}
            />
            <Area
              dataKey="sBand"
              name={`${t('whatif.scenario')} P10–P90`}
              stroke="none"
              fill={c.brand}
              fillOpacity={0.18}
              isAnimationActive={false}
            />
            <Line
              dataKey="bP50"
              name={`${t('whatif.baseline')} P50`}
              stroke={c.subtle}
              strokeWidth={2}
              strokeDasharray="5 4"
              dot={false}
              isAnimationActive={false}
            />
            <Line
              dataKey="sP50"
              name={`${t('whatif.scenario')} P50`}
              stroke={c.brand}
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
            <ReferenceLine y={0} stroke={c.line} />
            {delivery && <ReferenceLine x={delivery} stroke={c.brand} strokeWidth={2} />}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}
