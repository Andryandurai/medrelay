// TripPlan: "Today's trip plan" on the Transfers page, from GET /routing/plan (docs/engines/optim.md section 3).
// Approved transfers (plus PROPOSED ones in planning mode, include_proposed=true) bundled into multi-stop van routes by
// a pickup-and-delivery VRP (OR-Tools, a heuristic comparator, exact enumeration for small plans).
// Shows: a planning-mode switch; solver badges ('Proven optimal' only when solver.proved_optimal is true; the time-cap
// note for PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED; the heuristic-skipped note); savings tiles (km, INR, van time,
// trips) as plan vs the dedicated-trip baseline, with the baseline definition (baseline.method) printed next to them;
// vans as selectable rows (cold-chain styling: snowflake + 'Cold-chain van', dotted route on the map); the selected
// van's map (numbered stops) and ordered stop list (pickup / delivery, facility, medicines, arrival minute, load);
// unassigned transfers with their reasons; idle vans; and calm "Method notes" with the documented caveats.
// Roles: ADMIN, OFFICER, WAREHOUSE (the API answers 403 to others): other roles get a friendly note and no request.
// Every number is an API value (or a count of API rows). The plan is advisory and not stored.
import { useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  Clock,
  Coins,
  Home,
  Info,
  Lock,
  Route,
  ShieldCheck,
  Snowflake,
  Timer,
  Truck,
  Warehouse,
} from 'lucide-react'
import { useRoutingPlan } from '@/api/hooks'
import type { RoutingPlanOut, VehicleRoute } from '@/api/types'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { SectionCard } from '@/components/SectionCard'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { Tooltip } from '@/components/ui/tooltip'
import { formatINR, formatKm, formatMinutes, formatNumber, formatQty } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import { formatSolverDuration } from '@/components/studio/SolverStrip'
import { TripMap } from './TripMap'
import '@/components/studio/i18n'

const PLAN_ROLES = new Set(['ADMIN', 'OFFICER', 'WAREHOUSE'])

/** API percentages keep their one decimal (11.49 -> '11.5%', 53.0 -> '53%'). */
const pct = (v: number) => `${formatNumber(v, Number.isInteger(Math.round(v * 10) / 10) ? 0 : 1)}%`

/** Planning-mode switch (role="switch", 44 px target). */
function PlanningSwitch({
  checked,
  onChange,
  busy,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  busy: boolean
}) {
  const { t } = useTranslation()
  const hintId = useId()
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-describedby={hintId}
        onClick={() => onChange(!checked)}
        className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line-strong bg-surface px-3 text-sm font-medium hover:bg-surface-2"
      >
        <span
          aria-hidden
          className={cn(
            'relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors duration-150',
            checked ? 'bg-brand' : 'bg-line-strong',
          )}
        >
          <span
            className={cn(
              'absolute top-0.5 size-4 rounded-full bg-surface shadow-card transition-transform duration-150',
              checked ? 'translate-x-4.5' : 'translate-x-0.5',
            )}
          />
        </span>
        {t('wf.trip.includeProposed')}
      </button>
      {busy && <Spinner size={16} label={t('wf.trip.loading')} />}
      <span id={hintId} className="sr-only">
        {t('wf.trip.includeProposedHint')}
      </span>
    </div>
  )
}

function SolverBadges({ plan }: { plan: RoutingPlanOut }) {
  const { t } = useTranslation()
  const s = plan.solver
  const capped = s.status === 'PARTIAL_SUCCESS_LOCAL_OPTIMUM_NOT_REACHED'
  const limit =
    typeof plan.params?.time_limit_s === 'number' ? plan.params.time_limit_s : (s.time_limit_s as number | undefined)
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      {s.proved_optimal === true ? (
        <Tooltip content={t('wf.trip.provenHint')} side="bottom" align="start">
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- tooltip trigger: keyboard focus shows the hint */}
          <span tabIndex={0} className="inline-flex rounded-full focus-visible:outline-2">
            <Badge tone="brand" className="font-semibold">
              <ShieldCheck className="size-3.5" aria-hidden />
              {t('wf.trip.provenOptimal')}
            </Badge>
          </span>
        </Tooltip>
      ) : (
        <Badge tone="outline">{t('wf.trip.localOptimum')}</Badge>
      )}
      {capped && (
        <Badge tone="outline" className="text-ink">
          <Timer className="size-3.5" aria-hidden />
          {t('wf.trip.timeCap', { s: formatNumber(limit ?? 0) })}
        </Badge>
      )}
      {s.heuristic_skipped === true && <Badge tone="outline">{t('wf.trip.heuristicSkipped')}</Badge>}
      <span className="text-muted tabular-nums">
        {t('wf.trip.plannedIn', { ms: formatSolverDuration(s.total_ms ?? s.ms) })}
      </span>
      <Badge tone="neutral">{t('wf.trip.simulated')}</Badge>
    </div>
  )
}

function SavingsTile({
  icon: Icon,
  label,
  value,
  line,
  saves,
}: {
  icon: typeof Route
  label: string
  value: string
  line: string
  saves: string | null
}) {
  return (
    <div className="min-w-0 rounded-xl border border-line bg-surface p-3 shadow-card">
      <dt className="flex items-center gap-1.5 text-[13px] leading-[1.125rem] text-muted">
        <Icon className="size-4 text-subtle" aria-hidden />
        {label}
      </dt>
      <dd className="mt-1 space-y-0.5">
        <span className="block text-metric-sm tabular-nums">{value}</span>
        <span className="block text-xs text-muted tabular-nums">{line}</span>
        {saves && <span className="block text-xs font-semibold text-brand-ink tabular-nums">{saves}</span>}
      </dd>
    </div>
  )
}

function Savings({ plan }: { plan: RoutingPlanOut }) {
  const { t } = useTranslation()
  const { totals: tot, baseline: b, savings: s } = plan
  const plural = (n: number) => formatNumber(n)
  return (
    <div className="space-y-2">
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <SavingsTile
          icon={Route}
          label={t('wf.trip.kpiDistance')}
          value={formatKm(tot.distance_km)}
          line={t('wf.trip.vsDirect', { plan: formatKm(tot.distance_km), base: formatKm(b.distance_km) })}
          saves={s.km > 0 ? t('wf.trip.savesPct', { v: formatKm(s.km), pct: pct(s.km_pct) }) : null}
        />
        <SavingsTile
          icon={Coins}
          label={t('wf.trip.kpiCost')}
          value={formatINR(tot.cost_inr)}
          line={t('wf.trip.vsDirect', { plan: formatINR(tot.cost_inr), base: formatINR(b.cost_inr) })}
          saves={s.inr > 0 ? t('wf.trip.savesPct', { v: formatINR(s.inr), pct: pct(s.inr_pct) }) : null}
        />
        <SavingsTile
          icon={Clock}
          label={t('wf.trip.kpiTime')}
          value={formatMinutes(tot.duration_min)}
          line={t('wf.trip.vsDirect', { plan: formatMinutes(tot.duration_min), base: formatMinutes(b.duration_min) })}
          saves={s.minutes > 0 ? t('wf.trip.saves', { v: formatMinutes(s.minutes) }) : null}
        />
        <SavingsTile
          icon={Truck}
          label={t('wf.trip.kpiTrips')}
          value={plural(tot.vehicles_used)}
          line={t('wf.trip.tripsLine', {
            count: tot.vehicles_used,
            plan: plural(tot.vehicles_used),
            base: plural(b.trips),
          })}
          saves={s.trips > 0 ? t('wf.trip.saves', { v: plural(s.trips) }) : null}
        />
      </dl>
      <p className="text-xs leading-5 text-muted">
        <span className="font-semibold text-ink">{t('wf.trip.baseline')}:</span> {b.method}
        {b.served_only_by_bundling > 0 && <> {t('wf.trip.bundlingOnly', { count: b.served_only_by_bundling })}</>}
      </p>
    </div>
  )
}

function VanRow({ r, selected, onSelect }: { r: VehicleRoute; selected: boolean; onSelect: () => void }) {
  const { t } = useTranslation()
  const v = r.vehicle
  const shift = Math.max(0, Math.min(100, r.shift_used_pct))
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onSelect}
      className={cn(
        'w-full rounded-lg border px-3 py-2.5 text-left transition-colors duration-150',
        selected ? 'border-brand bg-brand-soft/60' : 'border-line bg-surface hover:bg-surface-2',
      )}
    >
      <span className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{v.code}</span>
        {v.cold_chain ? (
          <Badge tone="brand">
            <Snowflake className="size-3.5" aria-hidden />
            {t('wf.trip.coldVan')}
          </Badge>
        ) : (
          <Badge tone="neutral">
            <Truck className="size-3.5" aria-hidden />
            {t('wf.trip.standardVan')}
          </Badge>
        )}
        <span className="ml-auto text-xs text-muted tabular-nums">
          {t('wf.trip.transfers', { count: r.transfers })}
        </span>
      </span>
      <span className="mt-1 block truncate text-xs text-muted">{t('wf.trip.base', { name: v.base.name })}</span>
      <span className="mt-1 block text-xs text-muted tabular-nums">
        {formatKm(r.distance_km)} · {formatMinutes(r.duration_min)} · {formatINR(r.cost_inr)}
      </span>
      <span className="mt-2 flex items-center gap-2 text-xs text-muted">
        <span className="shrink-0">{t('wf.trip.shiftUsed')}</span>
        <span aria-hidden className="h-1.5 min-w-12 flex-1 overflow-hidden rounded-full bg-surface-2">
          <span className="block h-full rounded-full bg-brand" style={{ width: `${shift}%` }} />
        </span>
        <span className="shrink-0 font-semibold text-ink tabular-nums">{pct(r.shift_used_pct)}</span>
      </span>
      <span className="mt-1 block text-xs text-subtle tabular-nums">
        {t('wf.trip.peakLoad', { load: formatNumber(r.max_load), cap: formatNumber(v.capacity_units) })}
      </span>
    </button>
  )
}

function StopList({ r }: { r: VehicleRoute }) {
  const { t } = useTranslation()
  const base = r.vehicle.base
  return (
    <ol aria-label={t('wf.trip.stopsAria', { van: r.vehicle.code })} className="relative space-y-0">
      <li className="flex items-start gap-3 pb-3">
        <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted">
          <Home className="size-3.5" aria-hidden />
        </span>
        <div className="min-w-0 pt-0.5 text-sm">
          <p className="font-medium">
            {t('wf.trip.leaveBase')}: <FacilityName facility={base} link={false} />
          </p>
          <p className="text-xs text-muted tabular-nums">{t('wf.trip.atMinute', { t: formatMinutes(0) })}</p>
        </div>
      </li>
      {r.stops.map((s) => {
        const pickup = s.action === 'PICKUP'
        const ActionIcon = pickup ? ArrowUpFromLine : ArrowDownToLine
        return (
          <li key={s.seq} className="flex items-start gap-3 border-t border-line py-3">
            <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-brand text-xs font-bold text-brand-fg tabular-nums">
              {s.seq}
            </span>
            <div className="min-w-0 flex-1 space-y-1 text-sm">
              <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Badge tone={pickup ? 'outline' : 'neutral'} className="font-semibold text-ink">
                  <ActionIcon className="size-3.5" aria-hidden />
                  {t(`wf.trip.${s.action}`, { defaultValue: s.action })}
                </Badge>
                <span className="max-w-full min-w-0 font-medium">
                  <FacilityName facility={s.facility} link={false} />
                </span>
              </p>
              <ul className="space-y-0.5 text-xs">
                {(s.medicines ?? []).map((m) => (
                  <li
                    key={`${m.transfer_id}-${m.medicine.id}`}
                    className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5"
                  >
                    <MedicineName medicine={m.medicine} className="font-medium" />
                    {m.cold_chain && (
                      <Snowflake
                        className="size-3.5 shrink-0 text-brand-ink"
                        aria-label={t('wf.availability.coldChain')}
                        role="img"
                      />
                    )}
                    <span className="text-muted tabular-nums">
                      {formatQty(m.qty, m.medicine.unit)} · #{m.transfer_id}
                      {m.status === 'PROPOSED' && <> · {t('wf.trip.proposed')}</>}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="text-xs text-muted tabular-nums">
                {t('wf.trip.atMinute', { t: formatMinutes(s.arrive_minute) })} ·{' '}
                {t('wf.trip.loadAfter', { n: formatNumber(s.load_after) })}
              </p>
            </div>
          </li>
        )
      })}
      <li className="flex items-start gap-3 border-t border-line pt-3">
        <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted">
          <Home className="size-3.5" aria-hidden />
        </span>
        <div className="min-w-0 pt-0.5 text-sm">
          <p className="font-medium">
            {t('wf.trip.backAtBase')}: <FacilityName facility={base} link={false} />
          </p>
          <p className="text-xs text-muted tabular-nums">
            {t('wf.trip.atMinute', { t: formatMinutes(r.duration_min) })}
          </p>
        </div>
      </li>
    </ol>
  )
}

function TripPlanMethodNotes({ plan }: { plan: RoutingPlanOut }) {
  const { t } = useTranslation()
  const s = plan.solver
  const p = plan.params ?? {}
  const c = plan.cost_model
  const n = (k: string) => (typeof p[k] === 'number' ? (p[k] as number) : undefined)
  const inr = (v: unknown) => (typeof v === 'number' ? formatINR(v, { decimals: 2 }) : t('wf.trip.notAvailable'))
  return (
    <details className="group rounded-xl border border-line bg-surface">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-4 py-2 text-sm font-semibold">
        <Info className="size-4 text-subtle" aria-hidden />
        {t('wf.trip.notes')}
      </summary>
      <ul className="list-disc space-y-1.5 border-t border-line py-3 pr-4 pl-9 text-xs leading-5 text-muted">
        {n('shift_min') !== undefined && (
          <li>
            {t('wf.trip.noteModel', {
              cold: formatMinutes(n('max_cold_chain_min')),
              shift: formatMinutes(n('shift_min')),
              service: formatMinutes(n('service_min')),
            })}
          </li>
        )}
        {c && (
          <li>
            {t('wf.trip.noteCost', {
              n: formatNumber(c.fitted_on_routes),
              fixed: formatINR(c.fixed_inr, { decimals: 2 }),
              perKm: formatINR(c.per_km_inr, { decimals: 2 }),
              r2: formatNumber(c.r2, 3),
            })}
          </li>
        )}
        <li>{t('wf.trip.noteSolver', { method: s.method, status: s.status })}</li>
        {(s.ortools_cost_inr !== undefined || s.heuristic_cost_inr !== undefined || s.exact_cost_inr !== undefined) && (
          <li>
            {t('wf.trip.noteCompare', {
              ortools: inr(s.ortools_cost_inr),
              heuristic: inr(s.heuristic_cost_inr),
              exact: inr(s.exact_cost_inr),
            })}
          </li>
        )}
        <li>{t('wf.trip.noteOptimal')}</li>
        <li>{t('wf.trip.noteSavings')}</li>
        <li>{t('wf.trip.noteAdvisory')}</li>
      </ul>
    </details>
  )
}

export function TripPlan() {
  const { t } = useTranslation()
  const role = useAuth((s) => s.user?.role)
  const allowed = !!role && PLAN_ROLES.has(role)
  const [includeProposed, setIncludeProposed] = useState(false)
  const plan = useRoutingPlan(includeProposed, {
    enabled: allowed,
    keepPrevious: true,
    staleTime: 30_000,
    retry: false,
  })
  const data = plan.data
  const [vanId, setVanId] = useState<number | null>(null)
  const vans = useMemo(() => data?.vehicles ?? [], [data])
  const selected = vans.find((r) => r.vehicle.id === vanId) ?? vans[0]
  useEffect(() => {
    if (vanId !== null && !vans.some((r) => r.vehicle.id === vanId)) setVanId(null)
  }, [vans, vanId])

  if (!allowed)
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState icon={Lock} title={t('wf.trip.noAccessTitle')} description={t('wf.trip.noAccessBody')} />
      </div>
    )

  const busy = plan.isFetching && plan.isPlaceholderData
  const header = (
    <SectionCard
      title={t('wf.trip.title')}
      description={t('wf.trip.description')}
      icon={Route}
      actions={<PlanningSwitch checked={includeProposed} onChange={setIncludeProposed} busy={busy} />}
      bodyClassName="space-y-4"
    >
      {plan.error ? (
        <ErrorState compact error={plan.error} onRetry={() => plan.refetch()} />
      ) : !data ? (
        <div aria-busy="true" className="space-y-3">
          <span className="sr-only">{t('wf.trip.loading')}</span>
          <Skeleton className="h-6 w-64" />
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24 w-full rounded-xl" />
            ))}
          </div>
        </div>
      ) : data.transfers_considered === 0 ? (
        <EmptyState
          compact
          icon={Truck}
          title={t('wf.trip.emptyTitle')}
          description={t('wf.trip.emptyBody')}
          action={
            <div className="flex flex-wrap items-center justify-center gap-3">
              {!includeProposed && (
                // A fresh world has no approved transfers yet: one click plans with today's proposals (advisory).
                <Button variant="outline" onClick={() => setIncludeProposed(true)}>
                  <Truck className="size-4" aria-hidden />
                  {t('wf.trip.showPlanning')}
                </Button>
              )}
              <Link to="/redistribution" className="text-sm font-semibold text-brand-ink hover:underline">
                {t('wf.transfers.openStudio')}
              </Link>
            </div>
          }
        />
      ) : (
        <div className={cn('space-y-4', busy && 'opacity-60 transition-opacity duration-150')}>
          <SolverBadges plan={data} />
          <Savings plan={data} />
        </div>
      )}
    </SectionCard>
  )

  if (!data || plan.error || data.transfers_considered === 0) return header

  return (
    <div className={cn('space-y-4', busy && '[&>*:not(:first-child)]:opacity-60')}>
      {header}
      {vans.length > 0 && selected && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
          <SectionCard title={t('wf.trip.vanList')} className="self-start" bodyClassName="space-y-2">
            {vans.map((r) => (
              <VanRow
                key={r.vehicle.id}
                r={r}
                selected={r.vehicle.id === selected.vehicle.id}
                onSelect={() => setVanId(r.vehicle.id)}
              />
            ))}
            {data.idle_vehicles.length > 0 && (
              <div className="pt-1 text-xs text-muted">
                <p className="mb-1 flex items-center gap-1.5 font-semibold text-ink">
                  <Warehouse className="size-3.5 text-subtle" aria-hidden />
                  {t('wf.trip.idle')}
                </p>
                <ul className="flex flex-wrap gap-1.5">
                  {data.idle_vehicles.map((v) => (
                    <li key={v.code}>
                      <Badge tone="neutral">
                        {v.cold_chain ? (
                          <Snowflake className="size-3.5" aria-label={t('wf.trip.coldVan')} role="img" />
                        ) : null}
                        {v.code}
                      </Badge>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </SectionCard>
          <SectionCard
            title={t('wf.trip.stops', { van: selected.vehicle.code })}
            description={`${t('wf.trip.transfers', { count: selected.transfers })} · ${formatKm(selected.distance_km)} · ${formatMinutes(selected.duration_min)}`}
            bodyClassName="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]"
          >
            <TripMap route={selected} />
            <StopList r={selected} />
          </SectionCard>
        </div>
      )}
      {data.unassigned.length > 0 && (
        <SectionCard title={t('wf.trip.unassigned')} description={t('wf.trip.unassignedHint')} bodyClassName="p-0">
          <ul className="divide-y divide-line">
            {data.unassigned.map((u) => (
              <li key={u.transfer_id} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-3 text-sm">
                <Badge tone="neutral" className="font-semibold text-ink">
                  {t(`wf.trip.ureason.${u.reason_key}`, { defaultValue: u.reason_key })}
                </Badge>
                <div className="min-w-0 flex-1 space-y-0.5">
                  <p className="flex flex-wrap items-center gap-x-1.5">
                    <MedicineName medicine={u.medicine} className="font-medium" />
                    <span className="text-muted tabular-nums">
                      {formatQty(u.qty, u.medicine.unit)} · #{u.transfer_id}
                    </span>
                  </p>
                  <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                    <FacilityName facility={u.from_facility} link={false} />
                    <span aria-hidden>→</span>
                    <FacilityName facility={u.to_facility} link={false} />
                  </p>
                  <p className="text-xs text-muted">{u.reason}</p>
                </div>
              </li>
            ))}
          </ul>
        </SectionCard>
      )}
      <TripPlanMethodNotes plan={data} />
    </div>
  )
}

export default TripPlan
