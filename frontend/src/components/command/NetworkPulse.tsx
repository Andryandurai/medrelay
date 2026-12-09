// NetworkPulse (Command Centre hero): the lazy-loaded NetworkMap with facilities (GET /facilities) coloured by
// worst risk and transfer arcs (GET /transfers: APPROVED, DISPATCHED, IN_TRANSIT and RECEIVED in the last
// RECENT_DAYS simulated days). Clicking a marker opens the FacilityDrawer.
// Props: focusFacilityId? (pharmacist's own facility, pre-selected), className.
import { lazy, Suspense, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Activity } from 'lucide-react'
import { useFacilities, useSimState, useTransfers } from '@/api/hooks'
import type { FacilitySummary, Proposal } from '@/api/types'
import { LEVELS } from '@/api/types'
import type { MapArc } from '@/components/NetworkMap'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatNumber } from '@/lib/format'
import { diffDaysIso } from '@/components/forecast/dates'
import { FacilityDrawer } from './FacilityDrawer'
import './strings'

const NetworkMap = lazy(() => import('@/components/NetworkMap'))

export const RECENT_DAYS = 3
const MOVING = new Set(['APPROVED', 'DISPATCHED', 'IN_TRANSIT'])

/** Transfers shown as arcs: moving ones, plus RECEIVED within `recentDays` of the sim date. */
export function arcsFromTransfers(transfers: Proposal[], simDate: string | null | undefined, recentDays = RECENT_DAYS): MapArc[] {
  return transfers
    .filter((p) => {
      if (MOVING.has(p.status)) return true
      if (p.status === 'RECEIVED' && p.received_sim_date && simDate) {
        const ago = diffDaysIso(p.received_sim_date, simDate)
        return ago >= 0 && ago <= recentDays
      }
      return false
    })
    .filter((p) => Number.isFinite(p.from_facility.lat) && Number.isFinite(p.to_facility.lat))
    .map((p) => ({
      id: p.id,
      from: { lat: p.from_facility.lat, lon: p.from_facility.lon },
      to: { lat: p.to_facility.lat, lon: p.to_facility.lon },
      status: p.status,
    }))
}

const HEIGHT = 440

export function NetworkPulse({ focusFacilityId, className }: { focusFacilityId?: number | null; className?: string }) {
  const { t } = useTranslation()
  const fq = useFacilities()
  const tq = useTransfers()
  const sim = useSimState()
  const [openId, setOpenId] = useState<number | null>(null)
  const facilities = fq.data ?? []
  const arcs = useMemo(() => arcsFromTransfers(tq.data ?? [], sim.data?.current_sim_date), [tq.data, sim.data])
  const opened: FacilitySummary | null = facilities.find((f) => f.id === openId) ?? null
  const counts = LEVELS.map((l) => [l, facilities.filter((f) => f.worst_level === l).length] as const)

  return (
    <SectionCard
      id="network-pulse"
      title={t('command.mapTitle')}
      icon={Activity}
      description={t('command.mapDesc')}
      className={className}
      bodyClassName="p-0"
    >
      {fq.isError ? (
        <ErrorState compact error={fq.error} onRetry={() => fq.refetch()} />
      ) : fq.isLoading ? (
        <Skeleton className="m-4 h-[408px] rounded-xl" />
      ) : facilities.length === 0 ? (
        <EmptyState compact title={t('common.empty')} />
      ) : (
        <div>
          <Suspense fallback={<Skeleton className="h-[440px] w-full rounded-none" />}>
            <NetworkMap
              facilities={facilities}
              arcs={arcs}
              selectedId={openId ?? focusFacilityId ?? null}
              onSelect={(id) => setOpenId(id)}
              height={HEIGHT}
              className="rounded-none"
              ariaLabel={t('command.mapAria')}
            />
          </Suspense>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-4 py-2.5 text-xs text-muted">
            {counts.map(([l, n]) => (
              <span key={l} className="inline-flex items-center gap-1">
                <RiskChip level={l} size="sm" />
                <span className="font-semibold text-ink tabular-nums">{formatNumber(n)}</span>
              </span>
            ))}
            <span className="ml-auto inline-flex items-center gap-1.5">
              <span className="h-0 w-5 border-t-2 border-dashed border-brand" aria-hidden />
              {t('command.legendTransfers')}: <span className="font-semibold text-ink tabular-nums">{formatNumber(arcs.length)}</span>
            </span>
          </div>
          {/* Keyboard / screen-reader access to the facility drawer (map markers are mouse targets). */}
          <ul className="sr-only focus-within:not-sr-only focus-within:flex focus-within:flex-wrap focus-within:gap-2 focus-within:border-t focus-within:border-line focus-within:p-3 focus-within:text-sm">
            {facilities.map((f) => (
              <li key={f.id}>
                <button type="button" className="min-h-11 rounded-lg border border-line px-3" onClick={() => setOpenId(f.id)}>
                  {f.name}: {f.worst_level ?? t('risk.none')}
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
