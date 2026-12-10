// WhatIfPanel: "What if…?" for one facility x medicine (GET /whatif/risk, any role; pharmacists own facility only).
// Inputs: demand multiplier (slider ×0.5–×2), lead time (stepper, days; default = the engine's lead time for the
// series), on-hand change and incoming change (steppers + typed numbers). Inputs are debounced (300 ms) and the
// previous result stays on screen while the next one loads (the query keeps placeholder data).
// Output: today's baseline vs the scenario side by side (risk level, P(stock-out) within 7/14/30 days, days to
// stock-out P10/P50/P90, daily demand, cover, stock, lead time, extra units needed for the API's target), the
// projected stock band of both (WhatIfStockChart), a one-line live summary for screen readers, the stored-row note
// when the baseline differs from the stored engine row, and calm method notes. Every number comes from the API.
// Props: facilityId, medicineId, unit? (medicine unit for labels), className. Renders a SectionCard with
// data-tour="tour-whatif". No motion (values swap in place; reduced-motion safe).
import { useEffect, useId, useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, ChevronDown, FlaskConical, Info, Minus, Plus, RotateCcw, Sparkles } from 'lucide-react'
import { useWhatIfRisk } from '@/api/hooks'
import { isApiError } from '@/api/client'
import type { WhatIfOut, WhatIfParams, WhatIfState } from '@/api/types'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { TOUR_IDS } from '@/components/tour/steps'
import { Button } from '@/components/ui/button'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { Slider } from '@/components/ui/slider'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatDayRange, formatDays, formatNumber, formatPercent, unitLabel } from '@/lib/format'
import { cn } from '@/lib/utils'
import { WhatIfStockChart } from './WhatIfStockChart'
import './i18n'

export const DEMAND_MIN = 0.5
export const DEMAND_MAX = 2
const LEAD_MIN = 1
const LEAD_MAX = 90
const DEBOUNCE_MS = 300

/** Value that settles `ms` after the last change (the value must be referentially stable between changes). */
export function useDebounced<T>(value: T, ms = DEBOUNCE_MS): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms)
    return () => clearTimeout(id)
  }, [value, ms])
  return v
}

/** A step size that suits the series: 1, 2, 5, 10, 20, 50… near three days of demand. */
export function niceStep(dailyP50: number | null | undefined): number {
  const target = Math.max(1, (dailyP50 ?? 1) * 3)
  const pow = 10 ** Math.floor(Math.log10(target))
  for (const m of [1, 2, 5, 10]) if (m * pow >= target) return m * pow
  return 10 * pow
}

/** A real what-if payload (tests and odd proxies can hand back something else). */
function isWhatIf(d: unknown): d is WhatIfOut {
  const o = d as WhatIfOut | null
  return !!o && typeof o === 'object' && !!o.baseline && !!o.scenario && !!o.inputs
}

function clamp(n: number, lo: number, hi: number) {
  return Math.min(hi, Math.max(lo, n))
}

type StepperProps = {
  label: string
  hint: string
  value: number
  onChange: (n: number) => void
  step: number
  min: number
  max: number
  display?: string
  disabled?: boolean
  extra?: ReactNode
}

function Stepper({ label, hint, value, onChange, step, min, max, display, disabled, extra }: StepperProps) {
  const { t } = useTranslation()
  const id = useId()
  const [text, setText] = useState(String(value))
  useEffect(() => setText(String(value)), [value])
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        {display && <span className="text-sm font-semibold tabular-nums">{display}</span>}
      </div>
      <div className="flex items-center gap-1.5">
        <Button
          variant="outline"
          size="icon"
          aria-label={t('whatif.decrease', { what: label })}
          disabled={disabled || value <= min}
          onClick={() => onChange(clamp(value - step, min, max))}
        >
          <Minus className="size-4" aria-hidden />
        </Button>
        <input
          id={id}
          type="text"
          inputMode="numeric"
          disabled={disabled}
          aria-describedby={`${id}-hint`}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            const raw = e.target.value.trim().replace('−', '-')
            const n = Number(raw)
            if (raw !== '' && raw !== '-' && Number.isFinite(n)) onChange(clamp(Math.round(n), min, max))
          }}
          onBlur={() => setText(String(value))}
          className="min-h-11 w-full min-w-0 rounded-lg border border-line-strong bg-surface px-2 text-center text-sm tabular-nums focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:opacity-50"
        />
        <Button
          variant="outline"
          size="icon"
          aria-label={t('whatif.increase', { what: label })}
          disabled={disabled || value >= max}
          onClick={() => onChange(clamp(value + step, min, max))}
        >
          <Plus className="size-4" aria-hidden />
        </Button>
      </div>
      <p id={`${id}-hint`} className="text-xs text-muted">
        {hint}
      </p>
      {extra}
    </div>
  )
}

/** Signed change in percentage points as text: 0.053 -> "+5.3" (the caller adds the "pts" unit). */
export function signedPts(d: number | null | undefined): string | null {
  if (typeof d !== 'number' || !Number.isFinite(d)) return null
  const v = Math.round(d * 1000) / 10
  if (v === 0) return '0'
  return `${v > 0 ? '+' : '−'}${formatNumber(Math.abs(v), 1)}`
}

/** A what-if change, rounded first: "+3", "−1.25" (true minus), "0" when it rounds to nothing. */
function signedDelta(d: number | null | undefined, decimals = 0): string {
  if (typeof d !== 'number' || !Number.isFinite(d)) return '—'
  const r = Number(d.toFixed(decimals))
  if (r === 0) return '0'
  return `${r > 0 ? '+' : '−'}${formatNumber(Math.abs(r), decimals)}`
}

function Change({ text, dir }: { text: string; dir: number }) {
  return (
    <span className="inline-flex items-center justify-end gap-1 tabular-nums">
      {dir > 0 ? (
        <ArrowUp className="size-3.5 text-subtle" aria-hidden />
      ) : dir < 0 ? (
        <ArrowDown className="size-3.5 text-subtle" aria-hidden />
      ) : null}
      {text}
    </span>
  )
}

export function WhatIfPanel({
  facilityId,
  medicineId,
  unit,
  className,
}: {
  facilityId: number
  medicineId: number
  unit?: string | null
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const [demand, setDemand] = useState(1)
  const [lead, setLead] = useState<number | null>(null) // null = the engine's lead time for the series
  const [onHand, setOnHand] = useState(0)
  const [incoming, setIncoming] = useState(0)

  // Reset when the series changes (the page is reused across medicines).
  useEffect(() => {
    setDemand(1)
    setLead(null)
    setOnHand(0)
    setIncoming(0)
  }, [facilityId, medicineId])

  const params = useMemo<WhatIfParams>(() => {
    const p: WhatIfParams = {
      facility_id: facilityId,
      medicine_id: medicineId,
      demand_mult: Math.round(demand * 100) / 100,
    }
    if (lead !== null) p.lead_time_days = lead
    if (onHand) p.on_hand_delta = onHand
    if (incoming) p.incoming_delta = incoming
    return p
  }, [facilityId, medicineId, demand, lead, onHand, incoming])
  const debounced = useDebounced(params)
  const q = useWhatIfRisk(debounced)
  const d = isWhatIf(q.data) ? q.data : undefined
  const pending = debounced !== params || (q.isFetching && !!d)

  const base: WhatIfState | undefined = d?.baseline
  const scen: WhatIfState | undefined = d?.scenario
  const baseLead = d?.inputs.baseline_lead_time_days ?? null
  const leadValue = lead ?? baseLead
  const step = niceStep(base?.daily_p50)
  const horizon = d?.inputs.horizon_days ?? 60
  const isDefault = demand === 1 && (lead === null || lead === baseLead) && onHand === 0 && incoming === 0
  const targetUnits = d?.units_for_target.baseline_extra_units ?? null
  const units = (n: number | null | undefined) => unitLabel(unit, n ?? 0, lang)
  const pts = (delta: number) => {
    const v = signedPts(delta)
    return v === null ? '—' : t('whatif.pts', { v })
  }

  const reset = () => {
    setDemand(1)
    setLead(null)
    setOnHand(0)
    setIncoming(0)
  }

  const notFound = q.isError && isApiError(q.error) && (q.error.status === 404 || q.error.status === 409)

  const daysCell = (s: WhatIfState | undefined, k: 'days_p50') => {
    const v = s?.[k]
    return typeof v === 'number' ? formatDays(v) : t('whatif.none', { days: horizon })
  }
  const rangeCell = (s: WhatIfState | undefined) => {
    if (!s) return '—'
    if (typeof s.days_p10 !== 'number' && typeof s.days_p90 !== 'number') return t('whatif.none', { days: horizon })
    return formatDayRange(s.days_p10, s.days_p90, horizon)
  }

  type Row = { key: string; label: ReactNode; b: ReactNode; s: ReactNode; c: ReactNode }
  const rows: Row[] =
    base && scen
      ? [
          {
            key: 'level',
            label: t('whatif.level'),
            b: <RiskChip level={base.level} size="sm" />,
            s: <RiskChip level={scen.level} size="sm" />,
            c: base.level === scen.level ? <span className="text-subtle">=</span> : <span aria-hidden>→</span>,
          },
          ...(['p_stockout_7d', 'p_stockout_14d', 'p_stockout_30d'] as const).map((k, i) => ({
            key: k,
            label: t(['whatif.p7', 'whatif.p14', 'whatif.p30'][i]),
            b: formatPercent(base[k], 1),
            s: <span className="font-semibold">{formatPercent(scen[k], 1)}</span>,
            c: <Change text={pts(scen[k] - base[k])} dir={Math.sign(Math.round((scen[k] - base[k]) * 1000))} />,
          })),
          {
            key: 'range',
            label: t('whatif.daysRange'),
            b: rangeCell(base),
            s: rangeCell(scen),
            c: '',
          },
          {
            key: 'p50',
            label: t('whatif.daysP50'),
            b: daysCell(base, 'days_p50'),
            s: daysCell(scen, 'days_p50'),
            c:
              typeof base.days_p50 === 'number' && typeof scen.days_p50 === 'number' ? (
                <Change
                  text={signedDelta(scen.days_p50 - base.days_p50)}
                  dir={Math.sign(scen.days_p50 - base.days_p50)}
                />
              ) : (
                ''
              ),
          },
          {
            key: 'daily',
            label: t('whatif.daily'),
            b: formatNumber(base.daily_p50, 2),
            s: formatNumber(scen.daily_p50, 2),
            c: (
              <Change
                text={signedDelta(scen.daily_p50 - base.daily_p50, 2)}
                dir={Math.sign(Math.round((scen.daily_p50 - base.daily_p50) * 100))}
              />
            ),
          },
          {
            key: 'cover',
            label: t('whatif.cover'),
            b: formatDays(base.days_of_cover),
            s: formatDays(scen.days_of_cover),
            c: '',
          },
          {
            key: 'onhand',
            label: t('whatif.onHandRow'),
            b: formatNumber(base.on_hand),
            s: formatNumber(scen.on_hand),
            c: <Change text={signedDelta(scen.on_hand - base.on_hand)} dir={Math.sign(scen.on_hand - base.on_hand)} />,
          },
          {
            key: 'incoming',
            label: t('whatif.incomingRow'),
            b: formatNumber(base.incoming_qty),
            s: formatNumber(scen.incoming_qty),
            c: (
              <Change
                text={signedDelta(scen.incoming_qty - base.incoming_qty)}
                dir={Math.sign(scen.incoming_qty - base.incoming_qty)}
              />
            ),
          },
          {
            key: 'lead',
            label: t('whatif.leadRow'),
            b: formatDays(base.lead_time_days ?? baseLead),
            s: formatDays(scen.lead_time_days ?? d?.inputs.lead_time_days ?? null),
            c: '',
          },
          {
            key: 'target',
            label: (
              <span>
                {t('whatif.unitsTarget')}
                <span className="block text-xs font-normal text-muted">
                  {t('whatif.unitsTargetHint')}{' '}
                  <code className="font-mono text-[11px]">{d?.units_for_target.target}</code>
                </span>
              </span>
            ),
            b: formatNumber(d?.units_for_target.baseline_extra_units ?? null),
            s: <span className="font-semibold">{formatNumber(d?.units_for_target.scenario_extra_units ?? null)}</span>,
            c: '',
          },
        ]
      : []

  const stored = d?.stored
  const storedDiffers =
    !!stored &&
    !!base &&
    (stored.level !== base.level ||
      (typeof stored.p_stockout_14d === 'number' && Math.abs(stored.p_stockout_14d - base.p_stockout_14d) > 0.005))

  const headline =
    base && scen
      ? t('whatif.headline', {
          p14: formatPercent(scen.p_stockout_14d, 1),
          b14: formatPercent(base.p_stockout_14d, 1),
          from: t(`risk.${base.level}`, { defaultValue: base.level }),
          to: t(`risk.${scen.level}`, { defaultValue: scen.level }),
        })
      : ''

  return (
    <SectionCard
      tourId={TOUR_IDS.whatif}
      title={t('whatif.title')}
      icon={FlaskConical}
      description={t('whatif.description')}
      className={className}
      actions={
        <>
          <span
            aria-hidden
            className={cn('text-xs text-muted transition-opacity duration-150', pending ? 'opacity-100' : 'opacity-0')}
          >
            {t('whatif.updating')}
          </span>
          <Button variant="ghost" size="sm" onClick={reset} disabled={isDefault}>
            <RotateCcw className="size-4" aria-hidden />
            {t('whatif.reset')}
          </Button>
        </>
      }
    >
      {notFound ? (
        <EmptyState compact icon={FlaskConical} title={t('whatif.noForecast')} />
      ) : q.isError && !d ? (
        <ErrorState compact error={q.error} title={t('whatif.error')} onRetry={() => q.refetch()} />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,19rem)_minmax(0,1fr)]">
          {/* Inputs */}
          <fieldset className="min-w-0 space-y-4">
            <legend className="sr-only">{t('whatif.controls')}</legend>
            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-medium">{t('whatif.demand')}</span>
                <span className="text-sm font-semibold tabular-nums">
                  {t('whatif.demandValue', { v: formatNumber(demand, 1) })}
                </span>
              </div>
              <Slider
                value={demand}
                min={DEMAND_MIN}
                max={DEMAND_MAX}
                step={0.1}
                onValueChange={(v) => setDemand(Math.round(v * 10) / 10)}
                label={t('whatif.demandAria')}
                valueText={t('whatif.demandValue', { v: formatNumber(demand, 1) })}
              />
              <div aria-hidden className="flex justify-between text-[11px] text-subtle tabular-nums">
                <span>{t('whatif.demandValue', { v: formatNumber(DEMAND_MIN, 1) })}</span>
                <span>{t('whatif.demandValue', { v: '1' })}</span>
                <span>{t('whatif.demandValue', { v: formatNumber(DEMAND_MAX, 0) })}</span>
              </div>
              <p className="text-xs text-muted">{t('whatif.demandHint')}</p>
            </div>

            <Stepper
              label={t('whatif.lead')}
              hint={t('whatif.leadHint')}
              value={leadValue ?? LEAD_MIN}
              display={leadValue !== null ? t('whatif.days', { v: formatNumber(leadValue, 0) }) : undefined}
              disabled={leadValue === null}
              step={1}
              min={LEAD_MIN}
              max={LEAD_MAX}
              onChange={setLead}
            />

            <Stepper
              label={t('whatif.onHand')}
              hint={t('whatif.onHandHint')}
              value={onHand}
              display={`${signedDelta(onHand)} ${units(onHand)}`}
              disabled={!base}
              step={step}
              min={-(base?.on_hand ?? 0)}
              max={1_000_000}
              onChange={setOnHand}
              extra={
                typeof targetUnits === 'number' && targetUnits > 0 && onHand !== targetUnits ? (
                  <Button
                    variant="link"
                    size="sm"
                    className="h-auto min-h-11 text-left whitespace-normal"
                    title={t('whatif.tryTargetHint')}
                    onClick={() => setOnHand(targetUnits)}
                  >
                    <Sparkles className="size-4 shrink-0" aria-hidden />
                    {t('whatif.tryTarget', { n: formatNumber(targetUnits) })}
                  </Button>
                ) : null
              }
            />

            <Stepper
              label={t('whatif.incoming')}
              hint={t('whatif.incomingHint')}
              value={incoming}
              display={`${signedDelta(incoming)} ${units(incoming)}`}
              disabled={!base}
              step={step * 5}
              min={-(base?.incoming_qty ?? 0)}
              max={1_000_000}
              onChange={setIncoming}
              extra={
                d && d.inputs.incoming_delta > 0 && d.inputs.incoming_delta_date ? (
                  <p className="text-xs font-medium text-ink">
                    {t('whatif.arrives', { date: formatDate(d.inputs.incoming_delta_date, lang) })}
                  </p>
                ) : null
              }
            />

            <p className="flex items-start gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs text-muted">
              <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {t('whatif.label')}
            </p>
          </fieldset>

          {/* Results */}
          <div className="min-w-0 space-y-4">
            {!d ? (
              <div className="space-y-3">
                <Skeleton className="h-6 w-3/4" />
                <SkeletonText lines={6} />
                <Skeleton className="h-48 w-full" />
              </div>
            ) : (
              <>
                <p aria-live="polite" className="text-sm font-medium">
                  {headline}
                </p>
                <div className="overflow-x-auto">
                  <table className={cn('w-full text-sm transition-opacity duration-150', pending && 'opacity-70')}>
                    <caption className="sr-only">{t('whatif.title')}</caption>
                    <thead>
                      <tr className="border-b border-line text-xs text-muted">
                        <th scope="col" className="py-2 pr-3 text-left font-medium">
                          {t('whatif.measure')}
                        </th>
                        <th scope="col" className="px-3 py-2 text-right font-medium">
                          {t('whatif.baseline')}
                        </th>
                        <th scope="col" className="px-3 py-2 text-right font-medium text-ink">
                          {t('whatif.scenario')}
                        </th>
                        <th scope="col" className="hidden py-2 pl-3 text-right font-medium sm:table-cell">
                          {t('whatif.change')}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.key} className="border-b border-line last:border-0">
                          <th scope="row" className="py-2 pr-3 text-left font-normal text-muted">
                            {r.label}
                          </th>
                          <td className="px-3 py-2 text-right whitespace-nowrap tabular-nums">{r.b}</td>
                          <td className="bg-surface-2/60 px-3 py-2 text-right whitespace-nowrap tabular-nums">{r.s}</td>
                          <td className="hidden py-2 pl-3 text-right whitespace-nowrap text-muted sm:table-cell">
                            {r.c}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <WhatIfStockChart data={d} unitLabel={t('forecast.units')} />

                {storedDiffers && stored && (
                  <p className="flex items-start gap-2 rounded-lg border border-line px-3 py-2 text-xs text-muted">
                    <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    {t('whatif.storedDiffers', {
                      level: t(`risk.${stored.level}`, { defaultValue: stored.level ?? '—' }),
                      p14: formatPercent(stored.p_stockout_14d ?? null, 1),
                    })}
                  </p>
                )}

                <details className="group rounded-lg border border-line px-3 py-2 text-xs text-muted">
                  <summary className="flex min-h-9 cursor-pointer list-none items-center gap-2 font-medium text-ink pointer-coarse:min-h-11">
                    <Info className="size-3.5 text-brand" aria-hidden />
                    {t('whatif.notesTitle')}
                    <ChevronDown className="ml-auto size-4 text-subtle group-open:rotate-180" aria-hidden />
                  </summary>
                  <ul className="mt-2 list-disc space-y-1.5 pl-5">
                    <li>
                      {t('whatif.note1', {
                        paths: formatNumber(d.inputs.paths),
                        horizon: formatNumber(d.inputs.horizon_days),
                      })}
                    </li>
                    <li>{t('whatif.note2')}</li>
                    <li>{t('whatif.note3')}</li>
                    <li>{t('whatif.note4')}</li>
                  </ul>
                  {d.method && (
                    <p className="mt-2">
                      <span className="font-medium text-ink">{t('whatif.engineMethod')}:</span> {d.method}
                    </p>
                  )}
                </details>
              </>
            )}
          </div>
        </div>
      )}
    </SectionCard>
  )
}

export default WhatIfPanel
