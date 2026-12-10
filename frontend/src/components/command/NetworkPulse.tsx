// NetworkPulse (Command Centre hero): the lazy-loaded NetworkMap with facilities (GET /facilities) coloured by
// worst risk and transfer arcs: moving transfers (GET /transfers: APPROVED, DISPATCHED, IN_TRANSIT, plus RECEIVED
// in the last RECENT_DAYS simulated days) and the 3 most urgent PROPOSED transfers (GET /proposals?status=PROPOSED,
// the same query as PendingProposals, so the cache is shared) as grey arcs. Clicking a marker opens the
// FacilityDrawer.
// The legend sits in the card header (risk counts, Moving and Proposed keys); every arc carries
// a caption ("New transfer: B → A · 16 capsules") that the map shows when an approved arc lands; after the
// facilities refetch (e.g. '+1 day'), facilities whose worst level changed ping once and a chip counts them
// (with one calm line on why risks build up while proposals wait); hovering a briefing item spotlights its
// facility (mapFocus store).
// Props: focusFacilityId? (pharmacist's own facility, pre-selected), className.
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Activity, ArrowDown, ArrowUp, X } from 'lucide-react'
import { useFacilities, useProposals, useSimState, useTransfers } from '@/api/hooks'
import type { FacilitySummary, Level, Proposal } from '@/api/types'
import { LEVELS } from '@/api/types'
import type { MapArc } from '@/components/NetworkMap'
import { RiskChip, levelRank } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { MapLoading } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber, formatShortDate, unitLabel } from '@/lib/format'
import { diffDaysIso } from '@/components/forecast/dates'
import { useAuth } from '@/stores/auth'
import { FacilityDrawer } from './FacilityDrawer'
import { useMapFocus } from './mapFocus'
import './strings'

const NetworkMap = lazy(() => import('@/components/NetworkMap'))

export const RECENT_DAYS = 3
const MOVING = new Set(['APPROVED', 'DISPATCHED', 'IN_TRANSIT'])
/** Same filter object as PendingProposals, so both widgets share one cached query. */
const PROPOSED_FILTER = { status: 'PROPOSED' }
export const PROPOSED_ARCS = 3

type Caption = (p: Proposal) => string

function hasGeo(p: Proposal): boolean {
  return (
    Number.isFinite(p.from_facility.lat) &&
    Number.isFinite(p.from_facility.lon) &&
    Number.isFinite(p.to_facility.lat) &&
    Number.isFinite(p.to_facility.lon)
  )
}

function toArc(p: Proposal, caption?: Caption): MapArc {
  return {
    id: p.id,
    from: { lat: p.from_facility.lat, lon: p.from_facility.lon },
    to: { lat: p.to_facility.lat, lon: p.to_facility.lon },
    status: p.status,
    ...(caption ? { caption: caption(p) } : {}),
  }
}

/** Transfers shown as arcs: moving ones, plus RECEIVED within `recentDays` of the sim date. */
export function arcsFromTransfers(
  transfers: Proposal[],
  simDate: string | null | undefined,
  recentDays = RECENT_DAYS,
  caption?: Caption,
): MapArc[] {
  return transfers
    .filter((p) => {
      if (MOVING.has(p.status)) return true
      if (p.status === 'RECEIVED' && p.received_sim_date && simDate) {
        const ago = diffDaysIso(p.received_sim_date, simDate)
        return ago >= 0 && ago <= recentDays
      }
      return false
    })
    .filter(hasGeo)
    .map((p) => toArc(p, caption))
}

/** The `n` most urgent PROPOSED transfers (receiver risk first, then score), as grey arcs. */
export function proposedArcs(proposals: Proposal[], n = PROPOSED_ARCS, caption?: Caption): MapArc[] {
  return proposals
    .filter((p) => p.status === 'PROPOSED' && hasGeo(p))
    .map((p, i) => ({ p, i }))
    .sort((a, b) => levelRank(a.p.receiver_level) - levelRank(b.p.receiver_level) || b.p.score - a.p.score || a.i - b.i)
    .slice(0, n)
    .map(({ p }) => toArc(p, caption))
}

/** Facilities whose worst level changed between two snapshots: `worse` = now more severe. */
export function diffLevels(
  prev: Map<number, Level | null>,
  facilities: Pick<FacilitySummary, 'id' | 'worst_level'>[],
): { changed: { id: number; level: Level }[]; worse: number; better: number } {
  const changed: { id: number; level: Level }[] = []
  let worse = 0
  for (const f of facilities) {
    if (!prev.has(f.id)) continue
    const before = levelRank(prev.get(f.id) ?? null)
    const now = levelRank(f.worst_level)
    if (before === now) continue
    changed.push({ id: f.id, level: f.worst_level ?? 'LOW' })
    if (now < before) worse += 1
  }
  return { changed, worse, better: changed.length - worse }
}

// Last facility levels seen on the Command Centre, per user (module-level: survives route changes, so a
// '+7 days' on the Time Machine still shows what changed when the user comes back).
let levelMemory: { userId: number | null; levels: Map<number, Level | null> } | null = null

type Change = { key: number; worse: number; better: number }

const HEIGHT = 420

/** 24 x 8 legend key: a dashed line with a chevron, in the arc's colour. */
function ArcKey({ color }: { color: string }) {
  return (
    <svg width="24" height="8" viewBox="0 0 24 8" aria-hidden className="shrink-0">
      <line x1="0" y1="4" x2="17" y2="4" strokeWidth="2" strokeDasharray="4 4" style={{ stroke: color }} />
      <path
        d="M18 1 L22 4 L18 7"
        fill="none"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
        style={{ stroke: color }}
      />
    </svg>
  )
}

// The date is read at render time: after '+1 day' the facilities can refetch before /sim/state does.
function ChangeChip({
  change,
  date,
  onClose,
}: {
  change: Change
  date: string | null | undefined
  onClose: () => void
}) {
  const { t, i18n } = useTranslation()
  return (
    <div
      role="status"
      className="absolute top-3 right-3 z-[1000] flex max-w-[min(20rem,calc(100%-1.5rem))] animate-slide-up items-start gap-1 rounded-lg border border-line bg-surface/95 py-1 pr-1 pl-3 text-xs shadow-pop"
    >
      <div className="min-w-0 py-1.5">
        <p className="font-semibold text-ink">
          {t('command.changeOn', { date: formatShortDate(date ?? null, i18n.language) })}
        </p>
        {change.worse > 0 && (
          <p className="mt-0.5 flex items-center gap-1">
            <ArrowUp className="size-3.5 shrink-0 text-critical-fg" aria-hidden />
            {t('command.higherRisk', { count: change.worse })}
          </p>
        )}
        {change.better > 0 && (
          <p className="mt-0.5 flex items-center gap-1">
            <ArrowDown className="size-3.5 shrink-0 text-low-fg" aria-hidden />
            {t('command.lowerRisk', { count: change.better })}
          </p>
        )}
        {change.worse > 0 && (
          <p className="mt-1 leading-4 text-muted">
            {t('command.changeWhy')}{' '}
            <Link to="/redistribution" className="font-semibold text-brand-ink underline-offset-2 hover:underline">
              {t('command.changeReview')}
            </Link>
          </p>
        )}
      </div>
      <button
        type="button"
        onClick={onClose}
        aria-label={t('common.close')}
        className="inline-flex size-11 shrink-0 items-center justify-center rounded-md text-subtle hover:bg-surface-2 hover:text-ink"
      >
        <X className="size-4" aria-hidden />
      </button>
    </div>
  )
}

export function NetworkPulse({ focusFacilityId, className }: { focusFacilityId?: number | null; className?: string }) {
  const { t } = useTranslation()
  const fq = useFacilities()
  const tq = useTransfers()
  const pq = useProposals(PROPOSED_FILTER)
  const sim = useSimState()
  const userId = useAuth((s) => s.user?.id ?? null)
  const hoverId = useMapFocus((s) => s.hoverFacilityId)
  const [openId, setOpenId] = useState<number | null>(null)
  const facilities = useMemo(() => fq.data ?? [], [fq.data])
  const simDate = sim.data?.current_sim_date

  const caption = useMemo<Caption>(
    () => (p) =>
      t('command.newTransfer', {
        from: p.from_facility.label ?? p.from_facility.name,
        to: p.to_facility.label ?? p.to_facility.name,
        qty: formatNumber(p.qty),
        unit: unitLabel(p.medicine.unit, p.qty),
      }),
    [t],
  )
  const moving = useMemo(
    () => arcsFromTransfers(tq.data ?? [], simDate, RECENT_DAYS, caption),
    [tq.data, simDate, caption],
  )
  const proposed = useMemo(() => {
    const seen = new Set(moving.map((a) => a.id))
    return proposedArcs(
      (pq.data ?? []).filter((p) => !seen.has(p.id)),
      PROPOSED_ARCS,
      caption,
    )
  }, [pq.data, moving, caption])
  const arcs = useMemo(() => [...moving, ...proposed], [moving, proposed])
  const movingCount = moving.filter((a) => MOVING.has(a.status)).length

  // ---- B2: what changed since the last facilities snapshot ----
  const [change, setChange] = useState<Change | null>(null)
  const [pings, setPings] = useState<{ id: number; level: Level }[]>([])
  useEffect(() => {
    if (!fq.data) return
    const prev = levelMemory && levelMemory.userId === userId ? levelMemory.levels : null
    levelMemory = { userId, levels: new Map(fq.data.map((f) => [f.id, f.worst_level])) }
    if (!prev) return
    const d = diffLevels(prev, fq.data)
    if (!d.changed.length) return
    setPings(d.changed)
    setChange({ key: Date.now(), worse: d.worse, better: d.better })
  }, [fq.data, userId])
  useEffect(() => {
    if (!pings.length) return
    const id = setTimeout(() => setPings([]), 2000)
    return () => clearTimeout(id)
  }, [pings])
  useEffect(() => {
    if (!change) return
    const id = setTimeout(() => setChange((c) => (c?.key === change.key ? null : c)), 6000)
    return () => clearTimeout(id)
  }, [change])

  const opened: FacilitySummary | null = facilities.find((f) => f.id === openId) ?? null
  const counts = LEVELS.map((l) => [l, facilities.filter((f) => f.worst_level === l).length] as const)
  const loading = <MapLoading height={HEIGHT} label={t('command.mapLoading')} className="rounded-none rounded-b-xl" />

  const legend = (
    // eslint-disable-next-line jsx-a11y/no-redundant-roles -- role="list" restores the list semantics Safari drops when list-style is none
    <ul role="list" aria-label={t('command.legend')} className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      {counts.map(([l, n]) => (
        <li key={l} className="inline-flex items-center gap-1">
          <RiskChip level={l} size="sm" />
          <span className="text-xs font-semibold tabular-nums">{formatNumber(n)}</span>
        </li>
      ))}
      <li className="inline-flex items-center gap-1 text-xs text-muted">
        <ArcKey color="var(--mr-brand)" />
        {t('command.legendMoving')}
        <span className="font-semibold text-ink tabular-nums">{formatNumber(movingCount)}</span>
      </li>
      <li className="inline-flex items-center gap-1 text-xs text-muted">
        <ArcKey color="var(--mr-subtle)" />
        {t('command.legendProposed')}
        <span className="font-semibold text-ink tabular-nums">{formatNumber(proposed.length)}</span>
      </li>
    </ul>
  )

  return (
    <SectionCard
      id="network-pulse"
      tourId="network-pulse"
      title={t('command.mapTitle')}
      icon={Activity}
      description={t('command.mapDesc')}
      actions={facilities.length > 0 ? legend : undefined}
      className={className}
      bodyClassName="p-0"
    >
      {fq.isError ? (
        <ErrorState compact error={fq.error} onRetry={() => fq.refetch()} />
      ) : fq.isLoading ? (
        loading
      ) : facilities.length === 0 ? (
        <EmptyState compact title={t('common.empty')} />
      ) : (
        <div>
          <Suspense fallback={loading}>
            <NetworkMap
              facilities={facilities}
              arcs={arcs}
              selectedId={openId ?? focusFacilityId ?? null}
              onSelect={(id) => setOpenId(id)}
              height={HEIGHT}
              className="rounded-none rounded-b-xl"
              ariaLabel={t('command.mapAria')}
              intro
              arcsReady={tq.isSuccess && pq.isSuccess}
              memoryKey="command"
              pings={pings}
              focusId={hoverId ?? openId}
            >
              {change && <ChangeChip change={change} date={simDate} onClose={() => setChange(null)} />}
            </NetworkMap>
          </Suspense>
          {/* Keyboard / screen-reader access to the facility drawer (map markers are mouse targets). */}
          <ul className="sr-only focus-within:not-sr-only focus-within:flex focus-within:flex-wrap focus-within:gap-2 focus-within:border-t focus-within:border-line focus-within:p-3 focus-within:text-sm">
            {facilities.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  className="min-h-11 rounded-lg border border-line px-3"
                  onClick={() => setOpenId(f.id)}
                >
                  {f.name}: {f.worst_level ? t(`risk.${f.worst_level}`) : t('risk.none')}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <FacilityDrawer facility={opened} onClose={() => setOpenId(null)} />
    </SectionCard>
  )
}
