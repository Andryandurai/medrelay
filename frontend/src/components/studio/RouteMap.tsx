// RouteMap: the selected proposal's route on the NetworkMap (donor and receiver markers + one arc), with
// distance, travel time, batch and value underneath. The map is lazy-loaded (Leaflet is heavy).
// memoryKey="studio": when the proposal turns APPROVED the arc draws in teal with a landing ripple, together with
// the approval check in ProposalActions (no caption chip; the overlay already says it).
// Props: proposal (Proposal), height? (css, default 300).
import { lazy, Suspense, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Clock, Package, Route } from 'lucide-react'
import { useFacilities } from '@/api/hooks'
import type { Proposal } from '@/api/types'
import type { MapArc, MapFacility } from '@/components/NetworkMap'
import { MapLoading } from '@/components/ui/skeleton'
import { formatDate, formatINR, formatKm, formatMinutes, formatNumber, formatQty } from '@/lib/format'
import { RouteLine } from './shared'

const NetworkMap = lazy(() => import('@/components/NetworkMap'))

export function RouteMap({ proposal: p, height = 300 }: { proposal: Proposal; height?: number }) {
  const { t, i18n } = useTranslation()
  const facilities = useFacilities()
  const mapFacilities = useMemo<MapFacility[]>(() => {
    const byId = new Map((facilities.data ?? []).map((f) => [f.id, f]))
    const mk = (f: Proposal['from_facility'], fallback: MapFacility['worst_level']): MapFacility => {
      const s = byId.get(f.id)
      return {
        id: f.id,
        name: f.name,
        lat: f.lat,
        lon: f.lon,
        label: f.label,
        type: s?.type,
        worst_level: s ? s.worst_level : fallback,
      }
    }
    return [mk(p.from_facility, null), mk(p.to_facility, p.receiver_level)]
  }, [facilities.data, p.from_facility, p.to_facility, p.receiver_level])
  const arcs = useMemo<MapArc[]>(
    () => [{ id: p.id, from: p.from_facility, to: p.to_facility, status: p.status }],
    [p.id, p.from_facility, p.to_facility, p.status],
  )

  return (
    <div className="space-y-3">
      <Suspense fallback={<MapLoading height={height} label={t('wf.studio.mapLoading')} />}>
        <NetworkMap
          facilities={mapFacilities}
          arcs={arcs}
          memoryKey="studio"
          selectedId={p.to_facility.id}
          height={height}
          ariaLabel={`${t('wf.studio.mapAria')}: ${p.from_facility.name} → ${p.to_facility.name}`}
          className="border border-line"
        />
      </Suspense>
      <div className="text-sm">
        <RouteLine from={p.from_facility} to={p.to_facility} link />
      </div>
      {/* break-words: long Tamil labels ('வீணாவது தவிர்க்கப்பட்டது') wrap inside their tile instead of spilling out. */}
      <dl className="grid grid-cols-2 gap-2 text-sm break-words sm:grid-cols-4">
        <div className="rounded-lg bg-surface-2/60 px-3 py-2">
          <dt className="flex items-center gap-1 text-xs text-muted">
            <Route className="size-3.5" aria-hidden />
            {t('wf.studio.distance')}
          </dt>
          <dd className="font-semibold tabular-nums">{formatKm(p.distance_km)}</dd>
        </div>
        <div className="rounded-lg bg-surface-2/60 px-3 py-2">
          <dt className="flex items-center gap-1 text-xs text-muted">
            <Clock className="size-3.5" aria-hidden />
            {t('wf.studio.travel')}
          </dt>
          <dd className="font-semibold tabular-nums">{formatMinutes(p.travel_minutes)}</dd>
        </div>
        <div className="rounded-lg bg-surface-2/60 px-3 py-2">
          <dt className="text-xs text-muted">{t('wf.studio.value')}</dt>
          <dd className="font-semibold tabular-nums">{formatINR(p.value_inr)}</dd>
        </div>
        <div className="rounded-lg bg-surface-2/60 px-3 py-2">
          <dt className="text-xs text-muted">{t('wf.studio.wasteAvoidedLabel')}</dt>
          <dd className="font-semibold tabular-nums">{formatINR(p.waste_avoided_inr)}</dd>
        </div>
      </dl>
      <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
        <Package className="size-3.5" aria-hidden />
        <span className="font-medium text-ink">{t('wf.studio.batch')}:</span>
        {p.batch
          ? t('wf.studio.batchExpiry', {
              lot: p.batch.lot_no,
              date: formatDate(p.batch.expiry_date, i18n.language),
              days: formatNumber(p.batch.days_to_expiry),
            })
          : t('wf.studio.noBatch')}
        {p.shortfall_covered_units > 0 && (
          <span>
            · {formatQty(p.shortfall_covered_units, p.medicine.unit)} {t('wf.studio.shortfallCovered')}
          </span>
        )}
      </p>
    </div>
  )
}
