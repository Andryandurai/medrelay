// Impact analysis panels, all computed by POST /sim/impact:
//  - CostEffectiveness: transport INR per stock-out day avoided vs each baseline (ratio of replication means, 95%
//    bootstrap CI when R > 1), INR per unmet unit avoided, and the (small) expiry waste avoided.
//  - AttributionWaterfall: static max-min -> forecasting effect -> transfers effect -> MedRelay on stock-out days
//    (attribution.stockout_days + ablation policy), as an SVG waterfall with 95% CIs; the caption reads the
//    forecasting effect from the API interval (worse / better / no clear difference), so it never contradicts the
//    bars (attributionCaption). One unit (stock-out days). Static (no motion).
//  - SensitivityTornado: sensitivity.rows as a tornado of the low/high change in MedRelay stock-out days (or in the
//    gap to reactive), ranked as the API ranks them, with the lead-time finding footnoted from the API row.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ImpactOut, ImpactSensitivity, SensitivityRow } from '@/api/types'
import { CHART_COLORS, isNum, scale } from '@/components/models/svg'
import { Tabs } from '@/components/ui/tabs'
import { formatINR, formatNumber } from '@/lib/format'
import { replicationCount } from './kpis'

const signed = (v: number, d = 1) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${formatNumber(Math.abs(v), d)}`

/**
 * Caption key for the forecasting step's effect on stock-out days (positive = MedRelay's forecast alone is worse
 * than static max-min). With replications the 95% CI decides; a single replay can only report the sign.
 */
export function attributionCaption(
  fc: { ci95_low?: number | null; ci95_high?: number | null } | undefined,
  diff: number,
  n: number,
):
  | 'captionWorse'
  | 'captionBetter'
  | 'captionNone'
  | 'captionWorseSingle'
  | 'captionBetterSingle'
  | 'captionSameSingle' {
  if (n > 1 && isNum(fc?.ci95_low) && isNum(fc?.ci95_high)) {
    return fc.ci95_low > 0 ? 'captionWorse' : fc.ci95_high < 0 ? 'captionBetter' : 'captionNone'
  }
  return diff > 0 ? 'captionWorseSingle' : diff < 0 ? 'captionBetterSingle' : 'captionSameSingle'
}

export function CostEffectiveness({ data }: { data: ImpactOut }) {
  const { t } = useTranslation()
  const n = replicationCount(data)
  const rows = (['MEDRELAY_vs_STATIC_MAXMIN', 'MEDRELAY_vs_REACTIVE'] as const)
    .map((k) => ({ key: k, ce: data.cost_effectiveness?.[k] }))
    .filter((r) => r.ce)
  if (!rows.length) return <p className="text-sm text-muted">{t('impact.unc.none')}</p>
  const waste = rows[0].ce?.waste_inr_avoided?.mean
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {rows.map(({ key, ce }) => {
          const r = ce?.inr_per_stockout_day_avoided
          const unit = ce?.inr_per_unmet_unit_avoided
          const base = key.endsWith('STATIC_MAXMIN') ? 'STATIC_MAXMIN' : 'REACTIVE'
          return (
            <div key={key} className="rounded-lg border border-line p-3">
              <p className="text-xs font-medium text-muted">{t(`impact.unc.vs.${base}`)}</p>
              <p className="mt-1 text-metric-sm tabular-nums">{isNum(r?.estimate) ? formatINR(r.estimate) : '—'}</p>
              <p className="text-xs text-muted">{t('impact.ce.perDay')}</p>
              <p className="mt-1 text-xs text-subtle tabular-nums">
                {n > 1 && isNum(r?.ci95_low) && isNum(r?.ci95_high)
                  ? t('impact.ce.ci', { lo: formatINR(r.ci95_low), hi: formatINR(r.ci95_high) })
                  : t('impact.ce.single')}
              </p>
              {isNum(unit?.estimate) && (
                <p className="mt-1 text-xs text-subtle tabular-nums">
                  {t('impact.ce.perUnit', { v: formatINR(unit.estimate) })}
                </p>
              )}
            </div>
          )
        })}
      </div>
      {isNum(waste) && (
        <p className="text-xs text-muted">{t('impact.ce.waste', { v: formatINR(waste, { decimals: 0 }) })}</p>
      )}
    </div>
  )
}

export function AttributionWaterfall({ data }: { data: ImpactOut }) {
  const { t } = useTranslation()
  const a = data.attribution?.stockout_days
  const n = replicationCount(data)
  const start =
    n > 1
      ? data.uncertainty?.STATIC_MAXMIN?.stockout_days?.mean
      : data.policies.find((p) => p.key === 'STATIC_MAXMIN')?.kpis.stockout_days
  const f = a?.forecasting?.diff_mean
  const tr = a?.transfers?.diff_mean
  if (!isNum(start) || !isNum(f) || !isNum(tr)) return <p className="text-sm text-muted">{t('impact.unc.none')}</p>
  const mid = start + f
  const end = mid + tr
  const steps = [
    { key: 'start', label: t('impact.attr.start'), from: 0, to: start, kind: 'total' as const },
    { key: 'f', label: t('impact.attr.forecasting'), from: start, to: mid, kind: 'delta' as const, ci: a?.forecasting },
    { key: 'tr', label: t('impact.attr.transfers'), from: mid, to: end, kind: 'delta' as const, ci: a?.transfers },
    { key: 'end', label: t('impact.attr.end'), from: 0, to: end, kind: 'total' as const },
  ]
  const W = 440
  const H = 220
  const m = { l: 36, r: 10, t: 22, b: 40 }
  const max = Math.max(start, mid, end) * 1.15
  const y = scale(0, max, H - m.b, m.t)
  const band = (W - m.l - m.r) / steps.length
  const bw = Math.min(56, band * 0.55)
  const aria = t('impact.attr.aria', {
    start: formatNumber(start, 1),
    f: signed(f),
    tr: signed(tr),
    end: formatNumber(end, 1),
  })
  return (
    <div className="space-y-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={aria}>
        {[0, max / 2, max].map((v, i) => (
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
        {steps.map((s, i) => {
          const cx = m.l + band * i + band / 2
          const top = y(Math.max(s.from, s.to))
          const h = Math.max(2, Math.abs(y(s.from) - y(s.to)))
          const worse = s.kind === 'delta' && s.to > s.from
          const fill =
            s.key === 'end'
              ? CHART_COLORS.brand
              : s.kind === 'total'
                ? CHART_COLORS.baseline
                : worse
                  ? CHART_COLORS.baseline
                  : CHART_COLORS.brandSoft
          const stroke = s.kind === 'delta' ? (worse ? CHART_COLORS.muted : CHART_COLORS.brand) : 'none'
          const value = s.kind === 'total' ? formatNumber(s.to, 1) : signed(s.to - s.from)
          return (
            <g key={s.key}>
              <rect
                x={cx - bw / 2}
                y={top}
                width={bw}
                height={h}
                rx={3}
                fill={fill}
                stroke={stroke}
                strokeDasharray={worse ? '3 2' : undefined}
              />
              {i < steps.length - 1 && (
                <line
                  x1={cx + bw / 2}
                  x2={cx + band - bw / 2}
                  y1={y(s.to)}
                  y2={y(s.to)}
                  stroke={CHART_COLORS.lineStrong}
                  strokeDasharray="2 2"
                />
              )}
              <text
                x={cx}
                y={top - 6}
                textAnchor="middle"
                fontSize={11}
                fontWeight={700}
                fill={s.key === 'end' ? CHART_COLORS.brandInk : CHART_COLORS.ink}
              >
                {value}
              </text>
              <text x={cx} y={H - m.b + 14} textAnchor="middle" fontSize={10} fill={CHART_COLORS.muted}>
                {s.label}
              </text>
              {s.kind === 'delta' && n > 1 && isNum(s.ci?.ci95_low) && isNum(s.ci?.ci95_high) && (
                <text x={cx} y={H - m.b + 27} textAnchor="middle" fontSize={9} fill={CHART_COLORS.subtle}>
                  [{signed(s.ci.ci95_low)}, {signed(s.ci.ci95_high)}]
                </text>
              )}
            </g>
          )
        })}
      </svg>
      <p className="text-xs leading-5 text-muted">{t(`impact.attr.${attributionCaption(a?.forecasting, f, n)}`)}</p>
    </div>
  )
}

function TornadoChart({ rows, mode, base }: { rows: SensitivityRow[]; mode: 'mr' | 'gap'; base: number }) {
  const { t } = useTranslation()
  const d = (r: SensitivityRow, end: 'low' | 'high') =>
    mode === 'mr' ? r[end].delta_medrelay_stockout_days : r[end].delta_gap_stockout_days
  const ext = Math.max(1, ...rows.flatMap((r) => [Math.abs(d(r, 'low')), Math.abs(d(r, 'high'))])) * 1.15
  const W = 720
  const rowH = 46
  const m = { l: 250, r: 56, t: 10, b: 36 }
  const H = m.t + m.b + rows.length * rowH
  const x = scale(-ext, ext, m.l, W - m.r)
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="h-auto w-full max-w-3xl"
      role="img"
      aria-label={t(mode === 'mr' ? 'impact.sens.medrelay' : 'impact.sens.gap')}
    >
      {rows.map((_, i) =>
        i % 2 === 0 ? (
          <rect
            key={`bg${i}`}
            x={0}
            y={m.t + i * rowH}
            width={W}
            height={rowH}
            fill={CHART_COLORS.line}
            fillOpacity={0.25}
          />
        ) : null,
      )}
      <line x1={x(0)} x2={x(0)} y1={m.t} y2={H - m.b} stroke={CHART_COLORS.ink} />
      {[-ext, 0, ext].map((v, i) => (
        <text key={i} x={x(v)} y={H - m.b + 15} textAnchor="middle" fontSize={11} fill={CHART_COLORS.muted}>
          {signed(v, 0)}
        </text>
      ))}
      <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle" fontSize={11} fill={CHART_COLORS.subtle}>
        {t(mode === 'mr' ? 'impact.sens.axisMr' : 'impact.sens.axisGap', { base: formatNumber(base, 1) })}
      </text>
      {rows.map((r, i) => {
        const top = m.t + i * rowH
        return (
          <g key={r.parameter}>
            <text
              x={m.l - 10}
              y={top + rowH / 2 - 6}
              textAnchor="end"
              fontSize={12}
              fontWeight={600}
              fill={CHART_COLORS.ink}
            >
              {r.label.length > 38 ? `${r.label.slice(0, 37)}…` : r.label}
            </text>
            <text x={m.l - 10} y={top + rowH / 2 + 10} textAnchor="end" fontSize={11} fill={CHART_COLORS.muted}>
              {`${formatNumber(r.low.value, 2)} / ${formatNumber(r.baseline_value, 2)} / ${formatNumber(r.high.value, 2)} ${r.unit}`.trim()}
            </text>
            {(['low', 'high'] as const).map((e, j) => {
              const v = d(r, e)
              const x0 = Math.min(x(0), x(v))
              const w = Math.max(1.5, Math.abs(x(v) - x(0)))
              const cy = top + 8 + j * 16 + 6
              return (
                <g key={e}>
                  <rect
                    x={x0}
                    y={cy - 6}
                    width={w}
                    height={12}
                    rx={2}
                    fill={e === 'high' ? CHART_COLORS.brand : CHART_COLORS.baseline}
                  />
                  <text
                    x={v >= 0 ? x0 + w + 5 : x0 - 5}
                    y={cy}
                    textAnchor={v >= 0 ? 'start' : 'end'}
                    dominantBaseline="central"
                    fontSize={11}
                    fill={CHART_COLORS.ink}
                  >
                    {signed(v)}
                  </text>
                </g>
              )
            })}
          </g>
        )
      })}
    </svg>
  )
}

export function SensitivityTornado({ s }: { s: ImpactSensitivity }) {
  const { t } = useTranslation()
  const [mode, setMode] = useState<'mr' | 'gap'>('mr')
  const order = mode === 'mr' ? s.ranking_medrelay : s.ranking_gap
  const rows = [...s.rows].sort((a, b) => {
    const ia = order.indexOf(a.parameter)
    const ib = order.indexOf(b.parameter)
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)
  })
  const lead = s.rows.find((r) => r.parameter === 'facility_lead_time_days')
  const leadFinding = lead && lead.low.delta_medrelay_stockout_days > 0
  return (
    <div className="space-y-3">
      <Tabs
        ariaLabel={t('impact.sens.view')}
        idPrefix="sens"
        value={mode}
        onValueChange={(v) => setMode(v as 'mr' | 'gap')}
        tabs={[
          { value: 'mr', label: t('impact.sens.medrelay') },
          { value: 'gap', label: t('impact.sens.gap') },
        ]}
      />
      <div id={`sens-panel-${mode}`} role="tabpanel" aria-labelledby={`sens-${mode}`}>
        <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
          <li className="inline-flex items-center gap-1.5">
            <span
              className="inline-block h-2.5 w-4 rounded-sm"
              style={{ background: CHART_COLORS.baseline }}
              aria-hidden
            />
            {t('impact.sens.low')}
          </li>
          <li className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm bg-brand" aria-hidden />
            {t('impact.sens.high')}
          </li>
          <li>{t('impact.sens.reps', { n: s.replications })}</li>
        </ul>
        <TornadoChart
          rows={rows}
          mode={mode}
          base={mode === 'mr' ? s.baseline.medrelay_stockout_days : s.baseline.gap_stockout_days}
        />
        <ul className="sr-only">
          {rows.map((r) => (
            <li key={r.parameter}>
              {t('impact.sens.rowAria', {
                label: r.label,
                low: formatNumber(r.low.value, 2),
                high: formatNumber(r.high.value, 2),
                dlow: signed(mode === 'mr' ? r.low.delta_medrelay_stockout_days : r.low.delta_gap_stockout_days),
                dhigh: signed(mode === 'mr' ? r.high.delta_medrelay_stockout_days : r.high.delta_gap_stockout_days),
              })}
            </li>
          ))}
        </ul>
      </div>
      {leadFinding && lead && (
        <p className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-xs leading-5 text-muted">
          {t('impact.sens.leadNote', {
            low: formatNumber(lead.low.value, 1),
            mr: formatNumber(lead.low.medrelay_stockout_days, 1),
            base: formatNumber(s.baseline.medrelay_stockout_days, 1),
          })}
        </p>
      )}
    </div>
  )
}
