// ImpactCharts: small multiples (one horizontal bar chart per KPI, each on its own scale; never a dual axis).
// Policy identity is carried by the axis label, not colour: MedRelay is drawn in the brand colour, the two baseline
// policies in a neutral ink, and every bar has a direct value label. Each chart has a text summary for screen
// readers; the KPI table on the page is the full table view. Props: policies (ImpactOut['policies']), className.
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ImpactOut } from '@/api/types'
import { cn } from '@/lib/utils'
import { formatKpi, IMPACT_KPIS, serviceShare, type KpiKey } from './kpis'

type Row = { key: string; name: string; value: number; label: string }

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

function KpiChart({ kpi, policies }: { kpi: KpiKey; policies: ImpactOut['policies'] }) {
  const { t } = useTranslation()
  const rows: Row[] = policies.map((p) => {
    const raw = p.kpis[kpi]
    const value = kpi === 'service_level' ? serviceShare(raw) * 100 : raw
    return { key: p.key, name: p.name, value: Number.isFinite(value) ? value : 0, label: formatKpi(kpi, raw, true) }
  })
  const title = t(`impact.kpi.${kpi}`)
  const summary = rows.map((r) => `${r.name} ${r.label}`).join(', ')
  return (
    <figure className="min-w-0 rounded-lg border border-line p-3">
      <figcaption className="mb-1 text-sm font-semibold">{title}</figcaption>
      <p className="sr-only">{t('impact.chartAria', { measure: title, values: summary })}</p>
      <div className="h-32" aria-hidden>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} layout="vertical" margin={{ top: 2, right: 64, bottom: 2, left: 0 }} barCategoryGap={6}>
            <XAxis type="number" hide domain={[0, 'dataMax']} />
            <YAxis
              type="category"
              dataKey="name"
              width={112}
              tickLine={false}
              axisLine={false}
              tick={{ fill: 'var(--mr-muted)', fontSize: 12 }}
            />
            <Tooltip cursor={{ fill: 'var(--mr-surface-2)' }} content={<ChartTooltip />} isAnimationActive={false} />
            <Bar dataKey="value" radius={[0, 4, 4, 0]} maxBarSize={22} isAnimationActive={false}>
              {rows.map((r) => (
                <Cell key={r.key} fill={r.key === 'MEDRELAY' ? 'var(--mr-brand)' : 'var(--mr-subtle)'} />
              ))}
              <LabelList
                dataKey="label"
                position="right"
                style={{ fill: 'var(--mr-ink)', fontSize: 12, fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

export function ImpactCharts({ policies, className }: { policies: ImpactOut['policies']; className?: string }) {
  return (
    <div className={cn('grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3', className)}>
      {IMPACT_KPIS.map((k) => (
        <KpiChart key={k.key} kpi={k.key} policies={policies} />
      ))}
    </div>
  )
}
