// NetworkMap: the "Network Pulse" hero map (React-Leaflet). Lazy-load it in pages:
//   const NetworkMap = lazy(() => import('@/components/NetworkMap'))
// Props: facilities: FacilitySummary-like[] ({id, name, lat, lon, worst_level, label?}), arcs?: MapArc[]
// ({id, from:{lat,lon}, to:{lat,lon}, status}), selectedId?, onSelect?(facilityId), height? (css, default 420),
// className, ariaLabel?. Tiles: OpenStreetMap standard (no API key) with attribution, calmed by a CSS filter on
// the tile pane (.mr-map-tiles in index.css: greyscale in light mode, inverted in dark mode); fits all facilities.
// Markers are CircleMarkers coloured by worst_level (CSS vars), with a soft 2 s pulse on CRITICAL.
// Arcs are curved quadratic-Bezier polylines with flowing dashes (approved/dispatched/in transit), static when done.
// prefers-reduced-motion stops the pulse and the dash flow (index.css).
import { useEffect, useMemo } from 'react'
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from 'react-leaflet'
import { latLngBounds, type LatLngExpression, type LatLngTuple } from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { Level } from '@/api/types'
import { cn } from '@/lib/utils'

export type MapFacility = {
  id: number
  name: string
  lat: number
  lon: number
  worst_level: Level | null
  label?: string | null
  type?: string
}

export type MapArc = {
  id: string | number
  from: { lat: number; lon: number }
  to: { lat: number; lon: number }
  status: string
}

// Keyless basemap: CARTO now needs an API key and Esri needs an ArcGIS account for public apps, so the map uses
// OpenStreetMap's standard tiles (tile usage policy: attribution, normal browser referer, light traffic). The
// colourful OSM style is calmed with a CSS filter on the tile pane (see .mr-map-tiles in index.css).
const TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

/** Quadratic Bezier between two points, bowed perpendicular to the chord. */
export function bezierArc(
  from: { lat: number; lon: number },
  to: { lat: number; lon: number },
  bend = 0.22,
  steps = 32,
): LatLngTuple[] {
  const mx = (from.lat + to.lat) / 2
  const my = (from.lon + to.lon) / 2
  const dx = to.lat - from.lat
  const dy = to.lon - from.lon
  const cx = mx - dy * bend
  const cy = my + dx * bend
  const pts: LatLngTuple[] = []
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    const a = (1 - t) * (1 - t)
    const b = 2 * (1 - t) * t
    const c = t * t
    pts.push([a * from.lat + b * cx + c * to.lat, a * from.lon + b * cy + c * to.lon])
  }
  return pts
}

function arcClass(status: string): string {
  if (status === 'PROPOSED') return 'mr-arc mr-arc--PROPOSED mr-arc--animated'
  if (status === 'RECEIVED' || status === 'CLOSED') return 'mr-arc mr-arc--done'
  return 'mr-arc mr-arc--animated'
}

function FitBounds({ points }: { points: LatLngTuple[] }) {
  const map = useMap()
  const key = points.map((p) => p.join(',')).join(';')
  useEffect(() => {
    if (!points.length) return
    // No animation: an animated fit that is still running when the page changes (e.g. the data arrives just as
    // the user clicks another nav link) makes Leaflet read the removed map pane ("_leaflet_pos" of undefined).
    if (points.length === 1) map.setView(points[0], 11, { animate: false })
    else map.fitBounds(latLngBounds(points), { padding: [28, 28], maxZoom: 12, animate: false })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, key])
  return null
}

export function NetworkMap({
  facilities,
  arcs = [],
  selectedId,
  onSelect,
  height = 420,
  className,
  ariaLabel = 'Network map of facilities coloured by risk',
}: {
  facilities: MapFacility[]
  arcs?: MapArc[]
  selectedId?: number | null
  onSelect?: (facilityId: number) => void
  height?: number | string
  className?: string
  ariaLabel?: string
}) {
  const points = useMemo(() => facilities.map((f) => [f.lat, f.lon] as LatLngTuple), [facilities])
  const center: LatLngExpression = points[0] ?? [11.0, 78.0]
  const counts = facilities.reduce<Record<string, number>>((acc, f) => {
    const k = f.worst_level ?? 'NONE'
    acc[k] = (acc[k] ?? 0) + 1
    return acc
  }, {})
  const summary = `${facilities.length} facilities: ${['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']
    .filter((l) => counts[l])
    .map((l) => `${counts[l]} ${l.toLowerCase()}`)
    .join(', ')}${arcs.length ? `; ${arcs.length} transfers shown` : ''}.`

  return (
    <div className={cn('relative overflow-hidden rounded-xl', className)} style={{ height }}>
      <p className="sr-only">{`${ariaLabel}. ${summary}`}</p>
      <MapContainer
        center={center}
        zoom={10}
        scrollWheelZoom={false}
        className="h-full w-full"
        attributionControl
        aria-label={ariaLabel}
      >
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} maxZoom={19} className="mr-map-tiles" />
        <FitBounds points={points} />
        {arcs.map((a) => (
          <Polyline
            key={`arc-${a.id}-${a.status}`}
            positions={bezierArc(a.from, a.to)}
            // className / interactive only take effect when the layer is created (react-leaflet applies
            // pathOptions through setStyle, which ignores both), so they are direct props.
            className={arcClass(a.status)}
            interactive={false}
            pathOptions={{
              weight: a.status === 'PROPOSED' ? 2 : 3,
              dashArray: a.status === 'RECEIVED' || a.status === 'CLOSED' ? undefined : '6 8',
            }}
          />
        ))}
        {facilities
          .filter((f) => f.worst_level === 'CRITICAL')
          .map((f) => (
            <CircleMarker
              key={`pulse-${f.id}`}
              center={[f.lat, f.lon]}
              radius={f.type === 'WAREHOUSE' ? 11 : 9}
              className="mr-pulse"
              interactive={false}
              pathOptions={{ fill: false }}
            />
          ))}
        {facilities.map((f) => (
          <CircleMarker
            key={`m-${f.id}-${f.worst_level ?? 'NONE'}-${selectedId === f.id}`}
            center={[f.lat, f.lon]}
            radius={f.type === 'WAREHOUSE' ? 11 : 9}
            className={cn('mr-marker', `mr-marker--${f.worst_level ?? 'NONE'}`, selectedId === f.id && 'mr-marker--selected')}
            eventHandlers={onSelect ? { click: () => onSelect(f.id) } : undefined}
          >
            <Tooltip className="mr-map-tooltip" direction="top" offset={[0, -8]}>
              <span className="font-semibold">
                {f.label ? `${f.label} · ` : ''}
                {f.name}
              </span>
              <br />
              <span>{f.worst_level ?? 'No risk data'}</span>
            </Tooltip>
          </CircleMarker>
        ))}
      </MapContainer>
    </div>
  )
}

export default NetworkMap
