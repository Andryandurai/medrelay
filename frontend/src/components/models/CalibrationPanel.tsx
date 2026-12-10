// CalibrationPanel (Models page): are the P10/P50/P90 bands honest? Two views of
// GET /models/metrics -> calibration:
//  - "By quantile": a reliability diagram (nominal vs observed coverage) for P10/P50/P90, before (hollow, muted)
//    and after (filled, brand) the split-conformal calibration, for all series or one demand class
//    (calibration.overall / calibration.by_class), plus the same values as a table.
//  - "By lead day": observed P10 and P90 coverage for days ahead 1..14 (calibration.by_lead) with the nominal
//    10% / 90% reference lines.
// One unit per chart (coverage share 0..1). Static SVG (no motion). The root carries data-tour
// 'tour-models-calibration' (TOUR_IDS.modelsCalibration). Props: calibration (CalibrationOut).
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { CalibrationOut, CalibrationPoint } from '@/api/types'
import { TOUR_IDS } from '@/components/tour/steps'
import { Select } from '@/components/ui/select'
import { Tabs } from '@/components/ui/tabs'
import { formatPercent } from '@/lib/format'
import { CHART_COLORS, isNum, linePath, scale } from './svg'

const qLabel = (q: number) => `P${Math.round(q * 100)}`

function Reliability({ points }: { points: CalibrationPoint[] }) {
  const { t } = useTranslation()
  const W = 348
  const H = 240
  const m = { l: 54, r: 14, t: 12, b: 36 }
  const x = scale(0, 1, m.l, W - m.r)
  const y = scale(0, 1, H - m.b, m.t)
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="mx-auto h-auto w-full max-w-[24rem]"
      role="img"
      aria-label={t('models.cal.byQuantile')}
    >
      {[0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => (
        <g key={v}>
          <line x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} stroke={CHART_COLORS.line} />
          <text
            x={m.l - 6}
            y={y(v)}
            textAnchor="end"
            dominantBaseline="central"
            fontSize={11}
            fill={CHART_COLORS.muted}
          >
            {formatPercent(v)}
          </text>
        </g>
      ))}
      {[0.1, 0.5, 0.9].map((v) => (
        <text key={v} x={x(v)} y={H - m.b + 16} textAnchor="middle" fontSize={11} fill={CHART_COLORS.muted}>
          {qLabel(v)}
        </text>
      ))}
      <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle" fontSize={11} fill={CHART_COLORS.subtle}>
        {t('models.cal.nominal')}
      </text>
      <text
        x={10}
        y={(m.t + H - m.b) / 2}
        textAnchor="middle"
        fontSize={11}
        fill={CHART_COLORS.subtle}
        transform={`rotate(-90 10 ${(m.t + H - m.b) / 2})`}
      >
        {t('models.cal.observed')}
      </text>
      {/* perfect calibration */}
      <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke={CHART_COLORS.lineStrong} strokeDasharray="4 4" />
      {points.map((p) => {
        const b = p.observed_before
        const a = p.observed_after
        const cx = x(p.nominal)
        return (
          <g key={p.q}>
            {isNum(b) && isNum(a) && Math.abs(a - b) > 0.002 && (
              <line
                x1={cx}
                x2={cx}
                y1={y(b)}
                y2={y(a)}
                stroke={CHART_COLORS.brand}
                strokeWidth={2}
                strokeOpacity={0.5}
              />
            )}
            {isNum(b) && (
              <circle cx={cx} cy={y(b)} r={6} fill={CHART_COLORS.surface} stroke={CHART_COLORS.muted} strokeWidth={2} />
            )}
            {isNum(a) && <circle cx={cx} cy={y(a)} r={4.5} fill={CHART_COLORS.brand} />}
            {isNum(a) && (
              <text
                x={p.nominal > 0.7 ? cx - 10 : cx + 10}
                y={y(a)}
                textAnchor={p.nominal > 0.7 ? 'end' : 'start'}
                dominantBaseline="central"
                fontSize={11}
                fontWeight={600}
                fill={CHART_COLORS.brandInk}
              >
                {formatPercent(a, 1)}
              </text>
            )}
          </g>
        )
      })}
    </svg>
  )
}

function LeadChart({ rows }: { rows: CalibrationOut['by_lead'] }) {
  const { t } = useTranslation()
  const W = 420
  const H = 220
  const m = { l: 44, r: 40, t: 12, b: 36 }
  const maxLead = Math.max(14, ...rows.map((r) => r.lead))
  const x = scale(1, maxLead, m.l, W - m.r)
  const y = scale(0, 1, H - m.b, m.t)
  const p90 = rows.filter((r) => isNum(r.p90)).map((r) => [x(r.lead), y(r.p90 as number)] as [number, number])
  const p10 = rows.filter((r) => isNum(r.p10)).map((r) => [x(r.lead), y(r.p10 as number)] as [number, number])
  const last90 = p90[p90.length - 1]
  const last10 = p10[p10.length - 1]
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={t('models.cal.byLead')}>
      {[0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => (
        <g key={v}>
          <line x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} stroke={CHART_COLORS.line} />
          <text
            x={m.l - 6}
            y={y(v)}
            textAnchor="end"
            dominantBaseline="central"
            fontSize={11}
            fill={CHART_COLORS.muted}
          >
            {formatPercent(v)}
          </text>
        </g>
      ))}
      {[0.1, 0.9].map((v) => (
        <line
          key={v}
          x1={m.l}
          x2={W - m.r}
          y1={y(v)}
          y2={y(v)}
          stroke={CHART_COLORS.lineStrong}
          strokeDasharray="4 4"
        />
      ))}
      {[1, 7, 14]
        .filter((d) => d <= maxLead)
        .map((d) => (
          <text key={d} x={x(d)} y={H - m.b + 16} textAnchor="middle" fontSize={11} fill={CHART_COLORS.muted}>
            {d}
          </text>
        ))}
      <text x={(m.l + W - m.r) / 2} y={H - 4} textAnchor="middle" fontSize={11} fill={CHART_COLORS.subtle}>
        {t('models.cal.leadAxis')}
      </text>
      <path d={linePath(p10)} fill="none" stroke={CHART_COLORS.muted} strokeWidth={2} />
      <path d={linePath(p90)} fill="none" stroke={CHART_COLORS.brand} strokeWidth={2.5} />
      {p90.map(([cx, cy], i) => (
        <circle key={`a${i}`} cx={cx} cy={cy} r={2.5} fill={CHART_COLORS.brand} />
      ))}
      {p10.map(([cx, cy], i) => (
        <circle key={`b${i}`} cx={cx} cy={cy} r={2.5} fill={CHART_COLORS.muted} />
      ))}
      {last90 && (
        <text
          x={last90[0] + 6}
          y={last90[1]}
          dominantBaseline="central"
          fontSize={11}
          fontWeight={700}
          fill={CHART_COLORS.brandInk}
        >
          P90
        </text>
      )}
      {last10 && (
        <text
          x={last10[0] + 6}
          y={last10[1]}
          dominantBaseline="central"
          fontSize={11}
          fontWeight={600}
          fill={CHART_COLORS.muted}
        >
          P10
        </text>
      )}
    </svg>
  )
}

function Legend() {
  const { t } = useTranslation()
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block size-3 rounded-full border-2 border-muted bg-surface" aria-hidden />
        {t('models.cal.before')}
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block size-2.5 rounded-full bg-brand" aria-hidden />
        {t('models.cal.after')}
      </li>
      <li className="inline-flex items-center gap-1.5">
        <span className="inline-block w-4 border-t-2 border-dashed border-line-strong" aria-hidden />
        {t('models.cal.perfect')}
      </li>
    </ul>
  )
}

export function CalibrationPanel({ calibration }: { calibration: CalibrationOut }) {
  const { t } = useTranslation()
  const [view, setView] = useState<'q' | 'lead'>('q')
  const [cls, setCls] = useState('ALL')
  const classes = useMemo(() => Object.keys(calibration.by_class ?? {}).sort(), [calibration])
  const points = (cls === 'ALL' ? calibration.overall : calibration.by_class?.[cls]) ?? []
  const lead = calibration.by_lead ?? []
  const leadVals = (k: 'p10' | 'p90') => lead.map((r) => r[k]).filter(isNum)
  const span = (k: 'p10' | 'p90') => {
    const v = leadVals(k)
    return v.length ? [formatPercent(Math.min(...v)), formatPercent(Math.max(...v))] : ['—', '—']
  }

  return (
    <div data-tour={TOUR_IDS.modelsCalibration} className="space-y-3">
      <Tabs
        ariaLabel={t('models.cal.title')}
        idPrefix="cal"
        value={view}
        onValueChange={(v) => setView(v as 'q' | 'lead')}
        tabs={[
          { value: 'q', label: t('models.cal.byQuantile') },
          { value: 'lead', label: t('models.cal.byLead') },
        ]}
      />
      {view === 'q' ? (
        <div id="cal-panel-q" role="tabpanel" aria-labelledby="cal-q" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Legend />
            <Select
              aria-label={t('models.cal.classLabel')}
              className="w-44"
              value={cls}
              onChange={(e) => setCls(e.target.value)}
              options={[{ value: 'ALL', label: t('models.cal.all') }, ...classes.map((c) => ({ value: c, label: c }))]}
            />
          </div>
          <div className="grid items-center gap-4 2xl:grid-cols-[minmax(0,24rem)_1fr]">
            <Reliability points={points} />
            <div className="min-w-0 overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">{t('models.cal.title')}</caption>
                <thead className="text-xs text-muted">
                  <tr>
                    <th scope="col" className="py-1.5 pr-2 text-left font-semibold">
                      {t('models.cal.quantile')}
                    </th>
                    <th scope="col" className="px-2 py-1.5 text-right font-semibold">
                      {t('models.cal.nominal')}
                    </th>
                    <th scope="col" className="px-2 py-1.5 text-right font-semibold">
                      {t('models.cal.before')}
                    </th>
                    <th scope="col" className="py-1.5 pl-2 text-right font-semibold">
                      {t('models.cal.after')}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {points.map((p) => (
                    <tr key={p.q} className="border-t border-line">
                      <th scope="row" className="py-1.5 pr-2 text-left font-medium">
                        {qLabel(p.q)}
                        <span className="sr-only">
                          {' '}
                          {t('models.cal.aria', {
                            q: qLabel(p.q),
                            nominal: formatPercent(p.nominal),
                            before: formatPercent(p.observed_before, 1),
                            after: formatPercent(p.observed_after, 1),
                          })}
                        </span>
                      </th>
                      <td className="px-2 py-1.5 text-right tabular-nums text-muted">{formatPercent(p.nominal)}</td>
                      <td className="px-2 py-1.5 text-right tabular-nums">{formatPercent(p.observed_before, 1)}</td>
                      <td className="py-1.5 pl-2 text-right font-semibold tabular-nums text-brand-ink">
                        {formatPercent(p.observed_after, 1)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div id="cal-panel-lead" role="tabpanel" aria-labelledby="cal-lead" className="space-y-2">
          <p className="text-xs text-muted">{t('models.cal.leadHint')}</p>
          <p className="sr-only">
            {t('models.cal.leadAria', {
              min: span('p90')[0],
              max: span('p90')[1],
              min10: span('p10')[0],
              max10: span('p10')[1],
            })}
          </p>
          <LeadChart rows={lead} />
        </div>
      )}
      <ul className="space-y-1 text-xs text-muted">
        <li>{t('models.cal.noteConformal')}</li>
        <li>{t('models.cal.noteIntermittent')}</li>
      </ul>
    </div>
  )
}
