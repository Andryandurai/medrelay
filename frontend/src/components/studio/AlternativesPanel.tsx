// AlternativesPanel: "Alternatives considered" for the selected proposal (docs/engines/optim.md section 1).
// Rows come from GET /proposals/{id} (field `alternatives`, same rows as /proposals/{id}/alternatives): the other
// facilities that held the medicine, nearest first, each with the FIRST optimiser rule it fails (reason_key) as a calm
// neutral chip, its distance and shareable units, and for network roles the numbers behind the reason as short facts
// (the engine's own sentence then stays as hover text and screen-reader text); rows without numbers (pharmacists)
// show the sentence. HIGHER_COST rows were priced by a forced CP-SAT re-solve: they show how much worse the plan gets.
// A HIGHER_COST row with delta_objective < 0 shows a 'Chosen donor not proven best' chip (honest, from the API).
// The chosen donor is shown first for context; rows nearer than it are tagged, which answers "why not the nearest?".
// Pharmacists get redacted rows from the API (generic sentence, details {}): the numbers are hidden and a note says so.
// Props: proposal (Proposal; alternatives undefined while the detail loads), className?.
// No motion. Every number is an API value or a difference of two API values.
import { useTranslation } from 'react-i18next'
import {
  Ban,
  CalendarX2,
  CircleCheck,
  Coins,
  Hourglass,
  MapPin,
  MoveHorizontal,
  PackageX,
  ShieldHalf,
  Snowflake,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react'
import type { Proposal, ProposalAlternative } from '@/api/types'
import { FacilityName } from '@/components/EntityName'
import { TOUR_IDS } from '@/components/tour/steps'
import { Badge } from '@/components/ui/badge'
import { SkeletonText } from '@/components/ui/skeleton'
import { formatDays, formatINR, formatKm, formatMinutes, formatNumber, formatQty } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import './i18n'

const REASON_ICON: Record<string, LucideIcon> = {
  OWN_RISK: TriangleAlert,
  SAFETY_STOCK: ShieldHalf,
  NO_SURPLUS: PackageX,
  ROUTE_CLOSED: Ban,
  DISTANCE: MoveHorizontal,
  COLD_CHAIN: Snowflake,
  SHELF_LIFE: CalendarX2,
  USABLE_BEFORE_EXPIRY: Hourglass,
  HIGHER_COST: Coins,
}

/** Calm, neutral chip for a binding reason (risk colours stay for risk). */
export function ReasonChip({ reasonKey }: { reasonKey: string }) {
  const { t } = useTranslation()
  const Icon = REASON_ICON[reasonKey] ?? MapPin
  return (
    <Badge tone="neutral" className="shrink-0 font-semibold text-ink">
      <Icon className="size-3.5 text-subtle" aria-hidden />
      {t(`wf.alt.reason.${reasonKey}`, { defaultValue: reasonKey })}
    </Badge>
  )
}

type Fact = { label: string; value: string }

const num = (d: Record<string, unknown>, k: string): number | undefined =>
  typeof d[k] === 'number' && Number.isFinite(d[k] as number) ? (d[k] as number) : undefined

const signed = (n: number, s: string) => (n > 0 ? `+${s}` : n < 0 ? `−${s.replace(/^[-−]/, '')}` : s)

/** The numbers behind a binding reason (only keys the API sent; nothing for redacted rows). */
export function alternativeFacts(
  a: ProposalAlternative,
  t: (k: string, o?: Record<string, unknown>) => string,
): Fact[] {
  const d = (a.details ?? {}) as Record<string, unknown>
  const out: Fact[] = []
  const add = (label: string, value: string | undefined) => {
    if (value !== undefined) out.push({ label: t(`wf.alt.f.${label}`), value })
  }
  // Stock facts are plain counts (the row's "Available" line names the unit); keeps the chips short.
  const qty = (k: string) => {
    const v = num(d, k)
    return v === undefined ? undefined : formatNumber(v, Number.isInteger(v) ? 0 : 1)
  }
  switch (a.reason_key) {
    case 'HIGHER_COST': {
      const dObj = num(d, 'delta_objective')
      if (dObj !== undefined) add('worseBy', t('wf.alt.f.points', { n: signed(dObj, formatNumber(Math.abs(dObj))) }))
      const dUnmet = num(d, 'delta_unmet_units')
      if (dUnmet) add('unmet', signed(dUnmet, formatNumber(Math.abs(dUnmet))))
      const dWaste = num(d, 'delta_waste_units')
      if (dWaste) add('waste', signed(dWaste, formatNumber(Math.abs(dWaste))))
      const dTrips = num(d, 'delta_trips')
      if (dTrips) add('trips', signed(dTrips, formatNumber(Math.abs(dTrips))))
      const dCost = num(d, 'delta_trip_cost_inr')
      if (dCost !== undefined) add('tripCost', signed(dCost, formatINR(Math.abs(dCost))))
      add(
        'otherReceivers',
        num(d, 'units_given_to_other_receivers') ? qty('units_given_to_other_receivers') : undefined,
      )
      break
    }
    case 'NO_SURPLUS':
      add('onHand', qty('on_hand'))
      add('safety', qty('safety_stock'))
      add('aboveSafety', qty('capacity_above_safety_stock'))
      break
    case 'SAFETY_STOCK':
      add('onHand', qty('on_hand'))
      add('committed', qty('committed_out'))
      add('safety', qty('safety_stock'))
      break
    case 'OWN_RISK':
      if (typeof d.level === 'string') add('level', t(`risk.${d.level}`, { defaultValue: d.level }))
      add('onHand', qty('on_hand'))
      break
    case 'DISTANCE': {
      const lim = num(d, 'max_transfer_km')
      if (lim !== undefined) add('limit', formatKm(lim))
      break
    }
    case 'COLD_CHAIN': {
      const h = num(d, 'travel_hours')
      if (h !== undefined) add('travel', formatMinutes(h * 60))
      const max = num(d, 'max_cold_chain_hours')
      if (max !== undefined) add('limit', formatMinutes(max * 60))
      break
    }
    case 'SHELF_LIFE': {
      const left = num(d, 'remaining_on_arrival')
      if (left !== undefined) add('shelfLeft', formatDays(left))
      const min = num(d, 'min_remaining_shelf_days')
      if (min !== undefined) add('minShelf', formatDays(min))
      break
    }
    case 'USABLE_BEFORE_EXPIRY':
      add('usable', qty('max_usable_units'))
      add('minQty', qty('min_qty'))
      break
  }
  return out
}

export function AlternativesPanel({ proposal: p, className }: { proposal: Proposal; className?: string }) {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  const facilityScoped = user?.scope === 'FACILITY'
  const rows = p.alternatives
  const unit = p.medicine.unit

  const isRedacted = (a: ProposalAlternative) =>
    a.redacted === true || (facilityScoped && a.facility?.id !== user?.facility_id)
  const anyRedacted = (rows ?? []).some(isRedacted)
  const anyPriced = (rows ?? []).some((a) => a.reason_key === 'HIGHER_COST' && !isRedacted(a))

  return (
    <section
      aria-labelledby={`alt-title-${p.id}`}
      data-tour={TOUR_IDS.studioAlternatives}
      className={cn('flex min-w-0 flex-col rounded-xl border border-line bg-surface shadow-card', className)}
    >
      <div className="border-b border-line px-4 py-3">
        <h2 id={`alt-title-${p.id}`} className="text-base font-semibold">
          {t('wf.alt.title')}
        </h2>
        <p className="mt-0.5 text-xs text-muted">{t('wf.alt.description')}</p>
      </div>
      <div className="space-y-3 p-4">
        {/* The chosen donor first, for context. */}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-brand-soft px-3 py-2 text-sm">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-brand-ink">
            <CircleCheck className="size-4" aria-hidden />
            {t('wf.alt.chosen')}
          </span>
          <span className="min-w-0 font-medium">
            <FacilityName facility={p.from_facility} link={false} />
          </span>
          <span className="text-muted tabular-nums">
            {formatKm(p.distance_km)} · {formatQty(p.qty, unit)}
          </span>
        </div>

        {rows === undefined ? (
          <div aria-busy="true">
            <span className="sr-only">{t('common.loading')}</span>
            <SkeletonText lines={4} />
          </div>
        ) : rows.length === 0 ? (
          <p className="text-sm text-muted">{p.source === 'USER' ? t('wf.alt.noneUser') : t('wf.alt.none')}</p>
        ) : (
          <ul aria-label={t('wf.alt.listAria')} className="divide-y divide-line rounded-lg border border-line">
            {rows.map((a, i) => {
              const redacted = isRedacted(a)
              const facts = redacted ? [] : alternativeFacts(a, t)
              const nearer = typeof a.distance_km === 'number' && a.distance_km < p.distance_km
              const notProven =
                !redacted && a.reason_key === 'HIGHER_COST' && (num(a.details ?? {}, 'delta_objective') ?? 0) < 0
              const estimate =
                !redacted && typeof a.details?.method === 'string' && a.details.method.startsWith('estimate')
              return (
                <li key={`${a.facility?.id ?? 'x'}-${i}`} className="space-y-1.5 px-3 py-2.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 text-sm font-medium">
                      {a.facility ? (
                        <FacilityName facility={a.facility} link={false} />
                      ) : (
                        <span className="text-subtle">{t('trace.redactedRow')}</span>
                      )}
                    </div>
                    <span className="shrink-0 text-sm font-semibold tabular-nums">
                      <span className="sr-only">{t('wf.alt.distance')}: </span>
                      {formatKm(a.distance_km)}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted tabular-nums">
                    <ReasonChip reasonKey={a.reason_key} />
                    <span>
                      {t('wf.alt.available')}:{' '}
                      <span className="font-semibold text-ink">{formatQty(a.available_units, unit)}</span>
                    </span>
                    {nearer && (
                      <Badge tone="outline" className="py-0">
                        <MoveHorizontal className="size-3" aria-hidden />
                        {t('wf.alt.nearer')}
                      </Badge>
                    )}
                    {notProven && (
                      <Badge tone="outline" className="py-0 text-ink">
                        <TriangleAlert className="size-3" aria-hidden />
                        {t('wf.alt.notProven')}
                      </Badge>
                    )}
                    {estimate && (
                      <Badge tone="outline" className="py-0">
                        {t('wf.alt.estimate')}
                      </Badge>
                    )}
                  </div>
                  {/* The numbers when the API sent them (network roles), then the engine's sentence; otherwise only
                      the sentence. */}
                  {facts.length > 0 ? (
                    <div title={a.reason ?? undefined}>
                      <dl className="flex flex-wrap gap-1.5 text-xs">
                        {facts.map((f) => (
                          <div
                            key={f.label}
                            className="inline-flex items-center gap-1 rounded-md bg-surface-2 px-2 py-0.5"
                          >
                            <dt className="text-muted">{f.label}</dt>
                            <dd className="font-semibold tabular-nums">{f.value}</dd>
                          </div>
                        ))}
                      </dl>
                      {/* Shown, not only read out: "No surplus" next to "Above safety stock 15" needs the engine's
                          sentence (those units are needed for the donor's own projected demand). */}
                      {a.reason && <p className="mt-1.5 text-xs leading-5 text-muted">{a.reason}</p>}
                    </div>
                  ) : (
                    a.reason && <p className="text-xs leading-5 text-muted">{a.reason}</p>
                  )}
                </li>
              )
            })}
          </ul>
        )}

        {anyRedacted && <p className="text-xs text-muted">{t('wf.alt.redacted')}</p>}
        {anyPriced && <p className="text-xs text-muted">{t('wf.alt.method')}</p>}
      </div>
    </section>
  )
}
