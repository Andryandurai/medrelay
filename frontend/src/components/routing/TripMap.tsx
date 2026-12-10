// TripMap: one van's multi-stop route on the shared NetworkMap (lazy-loaded; Leaflet is heavy).
// Markers: the van's base (larger dot) and every stop facility, neutral grey (the plan is about logistics, not risk).
// Each stop facility carries its stop number(s) as the map badge ("2·3" when the van stops there twice).
// Legs: base -> stop 1 -> ... -> last stop -> base, skipping zero-length legs (consecutive actions at one facility),
// drawn as teal arcs with direction chevrons; the dash flow is the view's one ambient motion and stops under reduced
// motion (index.css). Cold-chain vans draw dotted legs (routing.css); a van chip with a snowflake sits above the map.
// Props: route (VehicleRoute from GET /routing/plan), height? (default 340).
import { lazy, Suspense, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Snowflake, Truck } from 'lucide-react'
import type { RouteFacility, VehicleRoute } from '@/api/types'
import type { MapArc, MapFacility } from '@/components/NetworkMap'
import { MapLoading } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import '@/components/studio/i18n'
import './routing.css'

const NetworkMap = lazy(() => import('@/components/NetworkMap'))

/** Map markers and legs for one van route (exported for tests). */
export function tripGeometry(route: VehicleRoute): { facilities: MapFacility[]; arcs: MapArc[] } {
  const base = route.vehicle.base
  const byId = new Map<number, { f: RouteFacility; seqs: number[] }>()
  const add = (f: RouteFacility, seq?: number) => {
    const e = byId.get(f.id) ?? { f, seqs: [] }
    if (seq !== undefined) e.seqs.push(seq)
    byId.set(f.id, e)
  }
  add(base)
  route.stops.forEach((s) => add(s.facility, s.seq))
  const facilities: MapFacility[] = [...byId.values()].map(({ f, seqs }) => ({
    id: f.id,
    name: f.name,
    lat: f.lat,
    lon: f.lon,
    worst_level: null,
    label: seqs.length ? seqs.join('·') : null,
    // NetworkMap draws WAREHOUSE markers larger: used here to mark the van's base.
    type: f.id === base.id ? 'WAREHOUSE' : undefined,
  }))
  const path: RouteFacility[] = [base, ...route.stops.map((s) => s.facility), base]
  const arcs: MapArc[] = []
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1]
    const b = path[i]
    if (a.id === b.id) continue
    arcs.push({
      id: `${route.vehicle.id}-${i}`,
      from: { lat: a.lat, lon: a.lon },
      to: { lat: b.lat, lon: b.lon },
      status: 'APPROVED',
    })
  }
  return { facilities, arcs }
}

export function TripMap({ route, height = 340 }: { route: VehicleRoute; height?: number }) {
  const { t } = useTranslation()
  const { facilities, arcs } = useMemo(() => tripGeometry(route), [route])
  const cold = route.vehicle.cold_chain
  return (
    <div className="space-y-2">
      {/* The van chip sits above the map, not over it, so it never hides a stop marker. */}
      <p className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-xs font-semibold">
        {cold ? (
          <Snowflake className="size-3.5 text-brand-ink" aria-hidden />
        ) : (
          <Truck className="size-3.5 text-brand-ink" aria-hidden />
        )}
        {route.vehicle.code} · {cold ? t('wf.trip.coldVan') : t('wf.trip.standardVan')}
      </p>
      <Suspense fallback={<MapLoading height={height} label={t('wf.trip.mapLoading')} />}>
        <NetworkMap
          key={route.vehicle.id}
          facilities={facilities}
          arcs={arcs}
          height={height}
          ariaLabel={t('wf.trip.mapAria', { van: route.vehicle.code, n: route.stops.length })}
          className={cn('mr-trip-map border border-line', cold && 'mr-trip-map--cold')}
        />
      </Suspense>
      <p className="text-xs text-muted">
        {t('wf.trip.legend')} {t('wf.trip.legendBase')} {cold && t('wf.trip.legendCold')}
      </p>
    </div>
  )
}

export default TripMap
