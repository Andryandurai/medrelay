// ImpactCharts: small multiples (one horizontal bar chart per KPI, each on its own scale; never a dual axis).
// Policy identity is carried by the axis label, not colour: MedRelay is drawn in the brand colour, the two baseline
// policies in a muted neutral, and every bar has a direct value label (MedRelay's in bold brand ink). Each chart has
// a text summary for screen readers; the KPI table on the page is the full table view. A zero value keeps a 2 px
// stub so its "0" label still shows. Axis labels are the translated short policy names (impact.short.<KEY>, falling
// back to shortPolicyName). Charts are grouped as 'Outcomes' (measures with a better direction, each
// caption showing MedRelay's change vs reactive) and 'Effort it took' (transfers, transport cost); bars grow chart by
// chart (700 ms, begin 300 + 90 x index ms) and are static under reduced motion.
// With R > 1 replications each bar is the mean over the replications and a whisker (drawn by the value
// label, scaled from the bar's own px-per-unit; Recharts' ErrorBar hid the bar layer in Edge) spans the 90%
// replication range (uncertainty p05..p95); the value label sits after the whisker. The caption shows
// MedRelay's change vs BOTH baselines (static max-min first: the strong baseline).
// Props: data (ImpactOut), className.
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ImpactOut } from '@/api/types'
import { formatSignedPercent } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { changeVs, formatKpi, IMPACT_KPIS, kpiValue, replicationCount, serviceShare, type KpiKey } from './kpis'

type Row = {
  key: string
  name: string
  short: string
  value: number
  label: string
  range?: string
  lo?: number
  hi?: number
}

/** Axis label: the policy name without its parenthesised description ("Reactive (order when empty, ...)" ->
 * "Reactive"), so three rows fit a small chart; the tooltip and the table keep the full name. */
export function shortPolicyName(name: string): string {
  const s = name.replace(/\s*\(.*\)\s*$/, '').trim()
  return s || name
}

function ChartTooltip({ active, payload }: { active?: boolean; payload?: { payload: Row }[] }) {
  if (!active || !payload?.length) return null
  const r = payload[0].payload
  return (
    <div className="rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs shadow-pop">
      <p className="font-semibold">{r.name}</p>
      <p className="tabular-nums text-muted">{r.label}</p>
      {r.range && <p className="tabular-nums text-subtle">{r.range}</p>}
    </div>
  )
}

const BASELINE_FILL = 'color-mix(in srgb, var(--mr-subtle) 38%, var(--mr-surface))'

function KpiChart({ kpi, data, index }: { kpi: KpiKey; data: ImpactOut; index: number }) {
  const { t } = useTranslation()
  const policies = data.policies
  const better = IMPACT_KPIS.find((k) => k.key === kpi)?.better ?? 'neutral'
  const strong = better === 'neutral' ? null : changeVs(data, kpi, 'STATIC_MAXMIN')
  const weak = better === 'neutral' ? null : changeVs(data, kpi, 'REACTIVE')
  // Teal only for an improvement over the strong baseline (2.4); a worse or equal result stays muted.
  const improved = strong !== null && (better === 'lower' ? strong < 0 : strong > 0)
  const animate = !prefersReducedMotion()
  const withReps = replicationCount(data) > 1
  const pct = (v: number) => (kpi === 'service_level' ? serviceShare(v) * 100 : v)
  const rows: Row[] = policies.map((p) => {
    const raw = kpiValue(data, p.key, kpi) ?? p.kpis[kpi]
    const value = pct(raw)
    const u = withReps ? data.uncertainty?.[p.key]?.[kpi] : undefined
    const lo = u && Number.isFinite(u.p05) ? pct(u.p05) : null
    const hi = u && Number.isFinite(u.p95) ? pct(u.p95) : null
    return {
      key: p.key,
      name: p.name,
      short: t(`impact.short.${p.key}`, { defaultValue: shortPolicyName(p.name) }),
      value: Number.isFinite(value) ? value : 0,
      label: formatKpi(kpi, raw, true),
      ...(lo !== null && hi !== null
        ? {
            lo,
            hi,
            range: `${formatKpi(kpi, u?.p05, true)} – ${formatKpi(kpi, u?.p95, true)}`,
          }
        : {}),
    }
  })
  const title = t(`impact.kpi.${kpi}`)
  const summary = rows.map((r) => `${r.name} ${r.label}${r.range ? ` (${r.range})` : ''}`).join(', ')
  return (
    <figure className="min-w-0 rounded-lg border border-line p-3">
      <figcaption className="mb-1 flex flex-wrap items-baseline justify-between gap-x-2 text-sm font-semibold">
        <span>{title}</span>
        {strong !== null && (
          <span className={cn('text-xs font-semibold tabular-nums', improved ? 'text-brand-ink' : 'text-muted')}>
            {weak !== null
              ? t('impact.vsBoth', { strong: formatSignedPercent(strong * 100), weak: formatSignedPercent(weak * 100) })
              : formatSignedPercent(strong * 100)}
          </span>
        )}
      </figcaption>
      <p className="sr-only">{t('impact.chartAria', { measure: title, values: summary })}</p>
      <div className="h-32" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            accessibilityLayer={false}
            data={rows}
            layout="vertical"
            margin={{ top: 2, right: 64, bottom: 2, left: 0 }}
            barCategoryGap={10}
          >
            <XAxis type="number" hide domain={[0, Math.max(1e-9, ...rows.map((r) => Math.max(r.value, r.hi ?? 0)))]} />
            <YAxis
              type="category"
              dataKey="short"
              width={96}
              tickLine={false}
              axisLine={false}
              tick={{ fill: 'var(--mr-muted)', fontSize: 12 }}
            />
            <Tooltip cursor={{ fill: 'var(--mr-surface-2)' }} content={<ChartTooltip />} isAnimationActive={false} />
            <Bar
              dataKey="value"
              radius={[0, 4, 4, 0]}
              maxBarSize={14}
              minPointSize={2}
              isAnimationActive={animate}
              animationBegin={300 + index * 90}
              animationDuration={700}
              animationEasing="ease-out"
            >
              {rows.map((r) => (
                <Cell key={r.key} fill={r.key === 'MEDRELAY' ? 'var(--mr-brand)' : BASELINE_FILL} />
              ))}
              <LabelList dataKey="label" position="right" content={<ValueLabel rows={rows} />} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/** Direct value label: baselines muted 500, MedRelay brand ink 700. */
function ValueLabel(props: {
  x?: number | string
  y?: number | string
  width?: number | string
  height?: number | string
  value?: number | string
  index?: number
  rows: Row[]
}) {
  const { rows, index = 0, value } = props
  const row = rows[index]
  const x0 = Number(props.x ?? 0)
  const w = Number(props.width ?? 0)
  const y = Number(props.y ?? 0) + Number(props.height ?? 0) / 2
  // Whisker p05..p95 in the bar's own scale (px per unit = width / value); skipped for zero-length bars.
  const ppu = row && row.value > 0 && w > 0 ? w / row.value : 0
  const whisker =
    row?.lo !== undefined && row?.hi !== undefined && ppu > 0 ? [x0 + row.lo * ppu, x0 + row.hi * ppu] : null
  const x = Math.max(x0 + w, whisker ? whisker[1] : 0) + 6
  const mr = row?.key === 'MEDRELAY'
  return (
    <g>
      {whisker && (
        <g stroke="var(--mr-ink)" strokeWidth={1.5}>
          <line x1={whisker[0]} x2={whisker[1]} y1={y} y2={y} />
          <line x1={whisker[0]} x2={whisker[0]} y1={y - 4} y2={y + 4} />
          <line x1={whisker[1]} x2={whisker[1]} y1={y - 4} y2={y + 4} />
        </g>
      )}
      <text
        x={x}
        y={y}
        dominantBaseline="central"
        style={{
          fill: mr ? 'var(--mr-brand-ink)' : 'var(--mr-muted)',
          fontSize: 12,
          fontVariantNumeric: 'tabular-nums',
          fontWeight: mr ? 700 : 500,
        }}
      >
        {value}
      </text>
    </g>
  )
}

const GROUPS: { id: 'outcomes' | 'effort'; keys: KpiKey[] }[] = [
  { id: 'outcomes', keys: IMPACT_KPIS.filter((k) => k.better !== 'neutral').map((k) => k.key) },
  { id: 'effort', keys: IMPACT_KPIS.filter((k) => k.better === 'neutral').map((k) => k.key) },
]

/** Chart index across both groups: drives the bar-growth stagger. */
const CHART_ORDER = GROUPS.flatMap((g) => g.keys)

export function ImpactCharts({ data, className }: { data: ImpactOut; className?: string }) {
  const { t } = useTranslation()
  const n = replicationCount(data)
  return (
    <div className={cn('space-y-5', className)}>
      <p className="text-xs text-muted">{n > 1 ? t('impact.bars.reps', { n }) : t('impact.bars.rep0')}</p>
      {GROUPS.map((g) => (
        <div key={g.id}>
          <h3 className="mb-2 text-xs font-semibold tracking-wider text-subtle uppercase">
            {t(`impact.group.${g.id}`)}
          </h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {g.keys.map((k) => (
              <KpiChart key={k} kpi={k} data={data} index={CHART_ORDER.indexOf(k)} />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
