// Forecast-quality panels for the Models page, all from GET /models/metrics:
//  - FvaHistogram: distribution of per-series FVA % (series[].fva_pct) in 10-point bins with the zero line, and
//    the fva summary (median, share positive, share significantly better / worse; DM is indicative).
//  - ModelSelectionBars: model_selection counts as horizontal bars.
//  - NestedSelection: selection_eval.nested_scaled_pinball for the five policies (lower is better) with the
//    honest note (the production rule ties the class rule; best-of-six is worse).
// Brand teal marks improvement (positive FVA, the production policy); everything else is neutral. No motion.
import { useTranslation } from 'react-i18next'
import type { FvaSummary, ModelSeries, SelectionEval } from '@/api/types'
import { formatNumber, formatPercent, formatSignedPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { CHART_COLORS, isNum, scale } from './svg'

const LO = -50
const HI = 80
const STEP = 10

export function FvaHistogram({ series, fva }: { series: ModelSeries[]; fva: FvaSummary | null | undefined }) {
  const { t } = useTranslation()
  const vals = series.map((s) => s.fva_pct).filter(isNum)
  const edges: number[] = []
  for (let e = LO; e < HI; e += STEP) edges.push(e)
  const counts = edges.map(() => 0)
  for (const v of vals) {
    const i = Math.min(edges.length - 1, Math.max(0, Math.floor((v - LO) / STEP)))
    counts[i] += 1
  }
  const W = 420
  const H = 190
  const m = { l: 34, r: 10, t: 16, b: 34 }
  const x = scale(LO, HI, m.l, W - m.r)
  const maxC = Math.max(1, ...counts)
  const y = scale(0, maxC, H - m.b, m.t)
  const binLabel = (i: number) =>
    i === 0 ? `≤ ${LO + STEP}` : i === edges.length - 1 ? `≥ ${edges[i]}` : `${edges[i]} … ${edges[i] + STEP}`
  const aria = t('models.fva.aria', {
    n: vals.length,
    bins: counts
      .map((c, i) => (c ? `${binLabel(i)}%: ${c}` : null))
      .filter(Boolean)
      .join(', '),
  })
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={aria}>
        {[0, maxC / 2, maxC].map((v, i) => (
          <g key={i}>
            <line x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} stroke={CHART_COLORS.line} />
            <text
              x={m.l - 6}
              y={y(v)}
              textAnchor="end"
              dominantBaseline="central"
              fontSize={10}
              fill={CHART_COLORS.muted}
            >
              {formatNumber(v)}
            </text>
          </g>
        ))}
        {counts.map((c, i) => {
          const x0 = x(edges[i]) + 1.5
          const w = x(edges[i] + STEP) - x(edges[i]) - 3
          const positive = edges[i] >= 0
          return (
            <g key={i}>
              <rect
                x={x0}
                y={y(c)}
                width={w}
                height={Math.max(0, H - m.b - y(c))}
                rx={2}
                fill={positive ? CHART_COLORS.brand : CHART_COLORS.baseline}
              />
              {c > 0 && (
                <text
                  x={x0 + w / 2}
                  y={y(c) - 4}
                  textAnchor="middle"
                  fontSize={10}
                  fill={positive ? CHART_COLORS.brandInk : CHART_COLORS.muted}
                >
                  {c}
                </text>
              )}
            </g>
          )
        })}
        <line x1={x(0)} x2={x(0)} y1={m.t - 6} y2={H - m.b} stroke={CHART_COLORS.ink} strokeWidth={1.5} />
        {[LO, -20, 0, 20, 50, HI].map((v) => (
          <text key={v} x={x(v)} y={H - m.b + 14} textAnchor="middle" fontSize={10} fill={CHART_COLORS.muted}>
            {v === LO ? `≤${v + STEP}` : v === HI ? `≥${v - STEP}` : v}
          </text>
        ))}
        <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle" fontSize={11} fill={CHART_COLORS.subtle}>
          {t('models.fva.axis')}
        </text>
      </svg>
      {fva && (
        <p className="text-xs text-muted tabular-nums">
          {t('models.fva.summary', {
            median: formatSignedPercent(fva.median, 1),
            pos: formatPercent(fva.share_positive, 1),
            sig: formatPercent(fva.share_significant, 1),
            neg: formatPercent(fva.share_naive_significant, 1),
          })}
        </p>
      )}
    </div>
  )
}

export function ModelSelectionBars({ counts }: { counts: Record<string, number> }) {
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1])
  const max = Math.max(1, ...rows.map((r) => r[1]))
  const total = rows.reduce((s, r) => s + r[1], 0)
  return (
    <ul className="space-y-2">
      {rows.map(([name, n]) => (
        <li key={name} className="grid grid-cols-[minmax(7rem,11rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate" title={name}>
            {name}
          </span>
          <span className="h-3 rounded-full bg-surface-2" aria-hidden>
            <span className="block h-3 rounded-full bg-brand" style={{ width: `${(n / max) * 100}%` }} />
          </span>
          <span className="w-20 text-right tabular-nums">
            <span className="font-semibold">{formatNumber(n)}</span>{' '}
            <span className="text-xs text-muted">({formatPercent(total ? n / total : null)})</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

const POLICY_ORDER = [
  'class_gated',
  'class_rule_v1',
  'class_gated_no_margin',
  'unconstrained',
  'seasonal_naive',
] as const

export function NestedSelection({ evalData }: { evalData: SelectionEval }) {
  const { t } = useTranslation()
  const v = evalData.nested_scaled_pinball ?? {}
  const prod = v.class_gated
  const rows = POLICY_ORDER.filter((k) => isNum(v[k])).map((k) => ({ key: k, value: v[k] as number }))
  const max = Math.max(...rows.map((r) => r.value), 0.0001)
  return (
    <div className="space-y-3">
      <ul className="space-y-2.5">
        {rows.map((r) => {
          const isProd = r.key === 'class_gated'
          const rel = isNum(prod) && !isProd ? ((r.value - prod) / prod) * 100 : null
          return (
            <li key={r.key} className="text-sm">
              <div className="mb-1 flex items-baseline justify-between gap-2">
                <span className={cn(isProd && 'font-semibold text-brand-ink')}>
                  {t(`models.nested.policy.${r.key}`)}
                </span>
                <span className="tabular-nums">
                  <span className={cn('font-semibold', isProd && 'text-brand-ink')}>{formatNumber(r.value, 4)}</span>
                  {rel !== null && (
                    <span className="ml-1.5 text-xs text-muted">
                      {t('models.nested.vsProd', { pct: formatSignedPercent(rel, Math.abs(rel) < 1 ? 2 : 1) })}
                    </span>
                  )}
                </span>
              </div>
              <span className="block h-2.5 rounded-full bg-surface-2" aria-hidden>
                <span
                  className="block h-2.5 rounded-full"
                  style={{
                    width: `${(r.value / max) * 100}%`,
                    background: isProd ? CHART_COLORS.brand : CHART_COLORS.baseline,
                  }}
                />
              </span>
            </li>
          )
        })}
      </ul>
      {isNum(prod) && isNum(v.class_rule_v1) && isNum(v.unconstrained) && (
        <p className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-xs leading-5 text-muted">
          {t('models.nested.note', {
            prod: formatNumber(prod, 4),
            rule: formatNumber(v.class_rule_v1, 4),
            unc: formatNumber(v.unconstrained, 4),
          })}
        </p>
      )}
    </div>
  )
}
