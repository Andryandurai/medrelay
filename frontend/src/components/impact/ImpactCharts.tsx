// ImpactCharts: small multiples (one horizontal bar chart per KPI, each on its own scale; never a dual axis).
// Policy identity is carried by the axis label, not colour: MedRelay is drawn in the brand colour, the two baseline
// policies in a muted neutral, and every bar has a direct value label (MedRelay's in bold brand ink). Each chart has
// a text summary for screen readers; the KPI table on the page is the full table view. A zero value keeps a 2 px
// stub so its "0" label still shows. Axis labels are the translated short policy names (impact.short.<KEY>, falling
// back to shortPolicyName). UI-POLISH D1: charts are grouped as 'Outcomes' (measures with a better direction, each
// caption showing MedRelay's change vs reactive) and 'Effort it took' (transfers, transport cost); bars grow chart by
// chart (700 ms, begin 300 + 90 x index ms) and are static under reduced motion.
// Props: policies (ImpactOut["policies"]), className.
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ImpactOut } from '@/api/types'
import { formatSignedPercent } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { changeVsReactive, formatKpi, IMPACT_KPIS, serviceShare, type KpiKey } from './kpis'

type Row = { key: string; name: string; short: string; value: number; label: string }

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
    </div>
  )
}

const BASELINE_FILL = 'color-mix(in srgb, var(--mr-subtle) 38%, var(--mr-surface))'

function KpiChart({ kpi, policies, index }: { kpi: KpiKey; policies: ImpactOut['policies']; index: number }) {
  const { t } = useTranslation()
  const better = IMPACT_KPIS.find((k) => k.key === kpi)?.better ?? 'neutral'
  const pct = better === 'neutral' ? null : changeVsReactive(policies, kpi)
  // Teal only for an improvement (2.4); a worse or equal result stays muted, so colour never flatters.
  const improved = pct !== null && (better === 'lower' ? pct < 0 : pct > 0)
  const animate = !prefersReducedMotion()
  const rows: Row[] = policies.map((p) => {
    const raw = p.kpis[kpi]
    const value = kpi === 'service_level' ? serviceShare(raw) * 100 : raw
    return {
      key: p.key,
      name: p.name,
      short: t(`impact.short.${p.key}`, { defaultValue: shortPolicyName(p.name) }),
      value: Number.isFinite(value) ? value : 0,
      label: formatKpi(kpi, raw, true),
    }
  })
  const title = t(`impact.kpi.${kpi}`)
  const summary = rows.map((r) => `${r.name} ${r.label}`).join(', ')
  return (
    <figure className="min-w-0 rounded-lg border border-line p-3">
      <figcaption className="mb-1 flex items-baseline justify-between gap-2 text-sm font-semibold">
        <span>{title}</span>
        {pct !== null && (
          <span className={cn('text-xs font-semibold tabular-nums', improved ? 'text-brand-ink' : 'text-muted')}>
            {t('impact.vsReactivePct', { pct: formatSignedPercent(pct * 100) })}
          </span>
        )}
      </figcaption>
      <p className="sr-only">{t('impact.chartAria', { measure: title, values: summary })}</p>
      <div className="h-32" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} layout="vertical" margin={{ top: 2, right: 64, bottom: 2, left: 0 }} barCategoryGap={10}>
            <XAxis type="number" hide domain={[0, 'dataMax']} />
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
  const x = Number(props.x ?? 0) + Number(props.width ?? 0) + 6
  const y = Number(props.y ?? 0) + Number(props.height ?? 0) / 2
  const mr = rows[index]?.key === 'MEDRELAY'
  return (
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
  )
}

const GROUPS: { id: 'outcomes' | 'effort'; keys: KpiKey[] }[] = [
  { id: 'outcomes', keys: IMPACT_KPIS.filter((k) => k.better !== 'neutral').map((k) => k.key) },
  { id: 'effort', keys: IMPACT_KPIS.filter((k) => k.better === 'neutral').map((k) => k.key) },
]

/** Chart index across both groups: drives the bar-growth stagger. */
const CHART_ORDER = GROUPS.flatMap((g) => g.keys)

export function ImpactCharts({ policies, className }: { policies: ImpactOut['policies']; className?: string }) {
  const { t } = useTranslation()
  return (
    <div className={cn('space-y-5', className)}>
      {GROUPS.map((g) => (
        <div key={g.id}>
          <h3 className="mb-2 text-xs font-semibold tracking-wider text-subtle uppercase">{t(`impact.group.${g.id}`)}</h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {g.keys.map((k) => (
              <KpiChart key={k} kpi={k} policies={policies} index={CHART_ORDER.indexOf(k)} />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
