// ExpiryHeatStrip: 13-week timeline of at-risk batches by expiry week ("Expiry Radar").
// Props: items (ExpiryRow[] from GET /expiry), startIso (sim date; the strip starts on that week's Monday),
// weeks? (default 13), selected (ISO Monday | null), onSelect(week | null) (clicking the selected week clears it).
// Cell intensity = INR at risk in that week relative to the busiest week (one-hue sequential ramp). Each cell is a
// 44 px button with a text label below (date + value), so colour is never the only cue.
import { useTranslation } from 'react-i18next'
import type { ExpiryRow } from '@/api/types'
import { formatINR, formatShortDate, parseIsoDate } from '@/lib/format'
import { cn } from '@/lib/utils'

export type WeekBucket = { week: string; value: number; units: number; count: number }

const DAY = 86_400_000

function iso(d: Date): string {
  return d.toISOString().slice(0, 10)
}

/** ISO Monday (YYYY-MM-DD) of the week containing `dateIso`. */
export function mondayOf(dateIso: string): string {
  const d = parseIsoDate(dateIso.slice(0, 10))
  const offset = (d.getUTCDay() + 6) % 7
  return iso(new Date(d.getTime() - offset * DAY))
}

/** Buckets rows into `weeks` consecutive weeks starting at the Monday of `startIso`. Rows outside are ignored. */
export function bucketByWeek(items: ExpiryRow[], startIso: string, weeks = 13): WeekBucket[] {
  const start = parseIsoDate(mondayOf(startIso)).getTime()
  const buckets: WeekBucket[] = Array.from({ length: weeks }, (_, i) => ({
    week: iso(new Date(start + i * 7 * DAY)),
    value: 0,
    units: 0,
    count: 0,
  }))
  const index = new Map(buckets.map((b, i) => [b.week, i]))
  for (const it of items) {
    const wk = it.expiry_week ? mondayOf(it.expiry_week) : mondayOf(it.expiry_date)
    const i = index.get(wk)
    if (i === undefined) continue
    const b = buckets[i]
    b.value += it.value_at_risk_inr || 0
    b.units += it.units_at_risk || 0
    b.count += 1
  }
  return buckets
}

/** 0 (nothing at risk) .. 5 (the busiest week). */
export function intensityStep(value: number, max: number): number {
  if (value <= 0 || max <= 0) return 0
  return Math.max(1, Math.min(5, Math.ceil((value / max) * 5)))
}

const MIX = [0, 22, 40, 58, 78, 100]

export function ExpiryHeatStrip({
  items,
  startIso,
  weeks = 13,
  selected,
  onSelect,
  className,
}: {
  items: ExpiryRow[]
  startIso: string
  weeks?: number
  selected: string | null
  onSelect: (week: string | null) => void
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const buckets = bucketByWeek(items, startIso, weeks)
  const max = Math.max(0, ...buckets.map((b) => b.value))
  const busiest = buckets.reduce<WeekBucket | null>((m, b) => (b.value > (m?.value ?? 0) ? b : m), null)
  const nonZero = buckets.filter((b) => b.value > 0).length

  return (
    <div className={className}>
      <div className="relative -mx-1 overflow-x-auto px-1 pb-1">
        <div
          role="group"
          aria-label={t('expiry.timeline')}
          className="grid min-w-[38rem] grid-cols-[repeat(13,minmax(0,1fr))] gap-1"
        >
          {buckets.map((b) => {
            const step = intensityStep(b.value, max)
            const active = selected === b.week
            const date = formatShortDate(b.week, i18n.language)
            return (
              <button
                key={b.week}
                type="button"
                aria-pressed={active}
                aria-label={
                  b.value > 0
                    ? t('expiry.weekAria', { date, value: formatINR(b.value), count: b.count })
                    : t('expiry.weekAriaNone', { date })
                }
                title={
                  b.value > 0
                    ? t('expiry.weekAria', { date, value: formatINR(b.value), count: b.count })
                    : t('expiry.weekAriaNone', { date })
                }
                onClick={() => onSelect(active ? null : b.week)}
                className={cn(
                  'group flex min-w-0 flex-col items-stretch gap-1 rounded-md p-0.5 text-left transition-colors duration-150 ease-out',
                  active ? 'ring-2 ring-brand' : 'hover:bg-surface-2',
                )}
              >
                <span
                  data-step={step}
                  className="block h-11 rounded-[4px] ring-1 ring-line ring-inset"
                  style={{
                    background:
                      step === 0
                        ? 'var(--mr-surface-2)'
                        : `color-mix(in srgb, var(--mr-high) ${MIX[step]}%, var(--mr-surface-2))`,
                  }}
                />
                <span className="truncate text-center text-[10px] leading-3 text-subtle sm:text-[11px]">{date}</span>
                <span className="truncate text-center text-[10px] leading-3 font-semibold tabular-nums sm:text-xs">
                  {b.value > 0 ? formatINR(b.value, { compact: true }) : '·'}
                </span>
              </button>
            )
          })}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
        <p>
          {busiest && nonZero > 0
            ? t('expiry.summary', {
                weeks: nonZero,
                date: formatShortDate(busiest.week, i18n.language),
                value: formatINR(busiest.value, { compact: true }),
              })
            : t('expiry.summaryNone')}
        </p>
        <div className="flex items-center gap-1.5" aria-hidden>
          <span>{t('expiry.less')}</span>
          {MIX.map((m, i) => (
            <span
              key={i}
              className="inline-block size-3 rounded-[3px] ring-1 ring-line ring-inset"
              style={{
                background:
                  i === 0 ? 'var(--mr-surface-2)' : `color-mix(in srgb, var(--mr-high) ${m}%, var(--mr-surface-2))`,
              }}
            />
          ))}
          <span>{t('expiry.more')}</span>
        </div>
      </div>
    </div>
  )
}
