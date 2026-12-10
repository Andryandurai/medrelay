// NetworkMap: the "Network Pulse" hero map (React-Leaflet). Lazy-load it in pages:
//   const NetworkMap = lazy(() => import('@/components/NetworkMap'))
// Props:
//   facilities: MapFacility[] ({id, name, lat, lon, worst_level, label?, type?})
//   arcs?: MapArc[] ({id, from:{lat,lon}, to:{lat,lon}, status, caption?}). PROPOSED = grey, static, thin dashes;
//          APPROVED / DISPATCHED / IN_TRANSIT = teal flowing dashes ("moving"); RECEIVED / CLOSED = solid green.
//          Every arc carries a direction chevron at t = .55.
//   selectedId?, onSelect?(facilityId), height? (css, default 420), className, ariaLabel?
//   intro?: once-per-session choreography (markers land by risk, CRITICAL last; arcs draw in; then the pulse
//           starts). Skipped under reduced motion or when sessionStorage 'mr-pulse-intro' is set.
//   arcsReady?: default true; gates the intro arcs and the arc memory until the arc queries have settled.
//   memoryKey?: 'command' | 'studio'. Remembers arc statuses across route changes: an arc that went
//           PROPOSED -> moving (or, on 'command', a new moving arc) draws in, a ripple lands at the receiver and
//           its `caption` shows in a chip for 5 s.
//   pings?: {id, level}[] one-shot rings on facilities (the consumer clears them).
//   focusId?: dims the other markers and the arcs not touching it, and draws a locate ring. Never pans.
//   children?: overlay rendered inside the wrapper (position it absolute with z-[1000]).
// Exports: bezierArc, bezierPoint (same maths).
// Tiles: OpenStreetMap standard (no API key) with attribution, calmed by a CSS filter on the tile pane
// (.mr-map-tiles in index.css). The wrapper is `isolate`, so Leaflet's z-index 400-1000 panes never paint over
// the sticky top bar or drawers. Letter badges (A/B/C) sit right of their dot; they never use `.mr-marker`
// (E2E counts path.mr-marker). Reduced motion: same final frame, nothing moves (index.css + JS checks).
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from 'react-leaflet'
import {
  divIcon,
  latLngBounds,
  type CircleMarker as LCircleMarker,
  type LatLngExpression,
  type LatLngTuple,
  type Polyline as LPolyline,
} from 'leaflet'
import { Truck } from 'lucide-react'
import 'leaflet/dist/leaflet.css'
import type { Level } from '@/api/types'
import { cn, prefersReducedMotion } from '@/lib/utils'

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
  /** Shown in a chip when the arc lands after an approval (memoryKey maps only). */
  caption?: string
}

// Keyless basemap: CARTO now needs an API key and Esri needs an ArcGIS account for public apps, so the map uses
// OpenStreetMap's standard tiles (tile usage policy: attribution, normal browser referer, light traffic). The
// colourful OSM style is calmed with a CSS filter on the tile pane (see .mr-map-tiles in index.css).
const TILE_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

const MOVING = new Set(['APPROVED', 'DISPATCHED', 'IN_TRANSIT'])
const INTRO_FLAG = 'mr-pulse-intro'

type Pt = { lat: number; lon: number }

function control(from: Pt, to: Pt, bend: number): [number, number] {
  const mx = (from.lat + to.lat) / 2
  const my = (from.lon + to.lon) / 2
  const dx = to.lat - from.lat
  const dy = to.lon - from.lon
  return [mx - dy * bend, my + dx * bend]
}

/** Point at `t` (0..1) on the quadratic Bezier that bezierArc draws. */
export function bezierPoint(from: Pt, to: Pt, t: number, bend = 0.22): LatLngTuple {
  const [cx, cy] = control(from, to, bend)
  const a = (1 - t) * (1 - t)
  const b = 2 * (1 - t) * t
  const c = t * t
  return [a * from.lat + b * cx + c * to.lat, a * from.lon + b * cy + c * to.lon]
}

/** Quadratic Bezier between two points, bowed perpendicular to the chord. */
export function bezierArc(from: Pt, to: Pt, bend = 0.22, steps = 32): LatLngTuple[] {
  const pts: LatLngTuple[] = []
  for (let i = 0; i <= steps; i++) pts.push(bezierPoint(from, to, i / steps, bend))
  return pts
}

function arcClass(status: string): string {
  if (status === 'PROPOSED') return 'mr-arc mr-arc--PROPOSED'
  if (status === 'RECEIVED' || status === 'CLOSED') return 'mr-arc mr-arc--done'
  return 'mr-arc mr-arc--animated'
}

function arcOptions(status: string) {
  if (status === 'PROPOSED') return { weight: 2, dashArray: '4 6' }
  if (status === 'RECEIVED' || status === 'CLOSED') return { weight: 3, dashArray: undefined }
  return { weight: 3, dashArray: '6 8' }
}

function markerRadius(f: MapFacility): number {
  if (f.type === 'WAREHOUSE') return 11
  return f.worst_level === 'CRITICAL' ? 10 : 8
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!)
}

function sessionFlag(): boolean {
  try {
    return sessionStorage.getItem(INTRO_FLAG) === '1'
  } catch {
    return true
  }
}

function samePt(a: Pt, b: Pt): boolean {
  return Math.abs(a.lat - b.lat) < 1e-6 && Math.abs(a.lon - b.lon) < 1e-6
}

/** Remembered arc statuses per memoryKey; survives route changes (module scope). */
const arcMemory = new Map<string, Map<string | number, string>>()

/** Names the map's keyboard stop: react-leaflet forwards only className, id and style to the container div, and
 * Leaflet makes that div focusable (tabindex=0) for its keyboard handler. */
function MapA11yName({ label }: { label: string }) {
  const map = useMap()
  useEffect(() => {
    const c = map.getContainer()
    c.setAttribute('role', 'region')
    c.setAttribute('aria-label', label)
  }, [map, label])
  return null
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
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` is the value of `points` (a new array each render)
  }, [map, key])
  return null
}

/** Direction chevron at t = .55; the angle comes from projected points at zoom 0, so it is zoom-invariant. */
function ArcChevron({ arc }: { arc: MapArc }) {
  const map = useMap()
  const icon = useMemo(() => {
    const a = map.project(bezierPoint(arc.from, arc.to, 0.5), 0)
    const b = map.project(bezierPoint(arc.from, arc.to, 0.6), 0)
    const deg = Math.round((Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI)
    return divIcon({
      className: arc.status === 'PROPOSED' ? 'mr-arc-chevron mr-arc-chevron--proposed' : 'mr-arc-chevron',
      // Turned by an SVG transform attribute, not an inline style: the CSP allows no style attributes.
      html:
        '<svg width="12" height="12" viewBox="0 0 12 12" overflow="visible" aria-hidden="true">' +
        `<g transform="rotate(${deg} 6 6)">` +
        '<path d="M3 2 L9 6 L3 10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
        'stroke-linejoin="round"/></g></svg>',
      iconSize: [12, 12],
      iconAnchor: [6, 6],
    })
  }, [map, arc.from, arc.to, arc.status])
  return <Marker position={bezierPoint(arc.from, arc.to, 0.55)} icon={icon} interactive={false} keyboard={false} />
}

/**
 * Draws an arc in from donor to receiver (cubic ease-out) with a head dot, then calls onDone so the parent
 * renders the normal arc. Under reduced motion it finishes at once (same final frame).
 */
function DrawnArc({
  arc,
  delayMs,
  durationMs,
  onDone,
}: {
  arc: MapArc
  delayMs: number
  durationMs: number
  onDone: () => void
}) {
  const pts = useMemo(() => bezierArc(arc.from, arc.to), [arc.from, arc.to])
  const [n, setN] = useState(0)
  const done = useRef(onDone)
  done.current = onDone
  useEffect(() => {
    if (prefersReducedMotion() || typeof requestAnimationFrame === 'undefined') {
      done.current()
      return
    }
    let raf = 0
    let start = 0
    const tick = (now: number) => {
      if (!start) start = now
      const p = Math.min((now - start) / durationMs, 1)
      const eased = 1 - Math.pow(1 - p, 3)
      setN(2 + Math.round(eased * (pts.length - 2)))
      if (p < 1) raf = requestAnimationFrame(tick)
      else done.current()
    }
    const timer = setTimeout(() => {
      raf = requestAnimationFrame(tick)
    }, delayMs)
    return () => {
      clearTimeout(timer)
      cancelAnimationFrame(raf)
    }
  }, [pts, delayMs, durationMs])
  if (n < 2) return null
  const proposed = arc.status === 'PROPOSED'
  return (
    <>
      <Polyline
        positions={pts.slice(0, n)}
        className={proposed ? 'mr-arc mr-arc--PROPOSED' : 'mr-arc'}
        interactive={false}
        pathOptions={{ weight: proposed ? 2 : 3 }}
      />
      <CircleMarker
        center={pts[n - 1]}
        radius={4}
        className={cn('mr-arc-head', proposed && 'mr-arc-head--PROPOSED')}
        interactive={false}
      />
    </>
  )
}

type Draw = { delayMs: number; durationMs: number; land: boolean }
type Phase = 'markers' | 'arcs' | 'live'

export function NetworkMap({
  facilities,
  arcs = [],
  selectedId,
  onSelect,
  height = 420,
  className,
  ariaLabel,
  intro = false,
  arcsReady = true,
  memoryKey,
  pings,
  focusId = null,
  children,
}: {
  facilities: MapFacility[]
  arcs?: MapArc[]
  selectedId?: number | null
  onSelect?: (facilityId: number) => void
  height?: number | string
  className?: string
  ariaLabel?: string
  intro?: boolean
  arcsReady?: boolean
  memoryKey?: 'command' | 'studio'
  pings?: { id: number; level: Level }[]
  focusId?: number | null
  children?: ReactNode
}) {
  const { t } = useTranslation()
  const label = ariaLabel ?? t('map.aria')
  const points = useMemo(() => facilities.map((f) => [f.lat, f.lon] as LatLngTuple), [facilities])
  const center: LatLngExpression = points[0] ?? [11.0, 78.0]

  // ---- (a) intro choreography: 'markers' -> 'arcs' -> 'live' (decided once, at mount) ----
  const [introOn] = useState(() => intro && !prefersReducedMotion() && !sessionFlag())
  const [phase, setPhase] = useState<Phase>(introOn ? 'markers' : 'live')
  const mountAt = useRef(typeof performance !== 'undefined' ? performance.now() : 0)
  const [drawing, setDrawing] = useState<Record<string, Draw>>({})
  const arcsRef = useRef(arcs)
  arcsRef.current = arcs

  useEffect(() => {
    if (phase !== 'markers') return
    const elapsed = performance.now() - mountAt.current
    const wait = arcsReady ? Math.max(0, 900 - elapsed) : Math.max(0, 1500 - elapsed)
    const timer = setTimeout(() => {
      const list = arcsRef.current
      const next: Record<string, Draw> = {}
      list.forEach((a, i) => {
        next[String(a.id)] = { delayMs: 120 * Math.min(i, 4), durationMs: 700, land: false }
      })
      setDrawing(next)
      setPhase('arcs')
      const n = list.length
      const liveIn = n === 0 ? 0 : Math.min(700 + 120 * (n - 1), 1100)
      setTimeout(() => setPhase('live'), liveIn)
    }, wait)
    return () => clearTimeout(timer)
  }, [phase, arcsReady])

  useEffect(() => {
    if (!introOn || phase !== 'live') return
    try {
      sessionStorage.setItem(INTRO_FLAG, '1')
    } catch {
      /* ignore */
    }
  }, [introOn, phase])

  // ---- (c) arc memory: approve -> draw-in, ripple and caption ----
  const [lands, setLands] = useState<{ key: string; at: LatLngTuple }[]>([])
  const [caption, setCaption] = useState<{ key: string; text: string } | null>(null)
  const captionFor = useRef<string | null>(null)
  const statusKey = arcs.map((a) => `${a.id}:${a.status}`).join('|')
  useEffect(() => {
    if (!memoryKey || !arcsReady) return
    const prev = arcMemory.get(memoryKey)
    const current = new Map<string | number, string>(arcs.map((a) => [a.id, a.status]))
    arcMemory.set(memoryKey, current)
    if (!prev || phase === 'markers') return
    const landed = arcs.filter((a) => {
      const before = prev.get(a.id)
      if (!MOVING.has(a.status)) return false
      if (before === 'PROPOSED') return true
      return memoryKey === 'command' && before === undefined
    })
    if (!landed.length) return
    setDrawing((d) => {
      const next = { ...d }
      landed.forEach((a, i) => {
        next[String(a.id)] = { delayMs: 120 * Math.min(i, 4), durationMs: 800, land: true }
      })
      return next
    })
    const first = landed.find((a) => a.caption)
    captionFor.current = first ? String(first.id) : null
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `statusKey` is the value of `arcs`; `phase` is read, not watched
  }, [memoryKey, arcsReady, statusKey])

  const drawingRef = useRef(drawing)
  drawingRef.current = drawing
  const finishDraw = (arc: MapArc) => {
    const key = String(arc.id)
    const land = drawingRef.current[key]?.land ?? false
    setDrawing((d) => {
      if (!d[key]) return d
      const next = { ...d }
      delete next[key]
      return next
    })
    if (!land) return
    const landKey = `${key}-${Date.now()}`
    setLands((l) => [...l, { key: landKey, at: [arc.to.lat, arc.to.lon] }])
    setTimeout(() => setLands((l) => l.filter((x) => x.key !== landKey)), 2000)
    if (captionFor.current === key && arc.caption) {
      captionFor.current = null
      const c = { key: landKey, text: arc.caption }
      setCaption(c)
      setTimeout(() => setCaption((cur) => (cur?.key === c.key ? null : cur)), 5000)
    }
  }

  // ---- (e) focus: dim the others through layer refs (className is applied only at creation) ----
  const markerLayers = useRef(new Map<number, LCircleMarker>())
  const arcLayers = useRef(new Map<string, { layer: LPolyline; arc: MapArc }>())
  const focused = focusId != null ? (facilities.find((f) => f.id === focusId) ?? null) : null
  useEffect(() => {
    markerLayers.current.forEach((layer, id) => {
      layer.getElement()?.classList.toggle('mr-dim', focused != null && id !== focused.id)
    })
    arcLayers.current.forEach(({ layer, arc }) => {
      const touches = focused != null && (samePt(arc.from, focused) || samePt(arc.to, focused))
      layer.getElement()?.classList.toggle('mr-arc--dim', focused != null && !touches)
    })
  })

  // ---- screen-reader summary ----
  const counts = facilities.reduce<Record<string, number>>((acc, f) => {
    const k = f.worst_level ?? 'NONE'
    acc[k] = (acc[k] ?? 0) + 1
    return acc
  }, {})
  const moving = arcs.filter((a) => MOVING.has(a.status)).length
  const proposed = arcs.filter((a) => a.status === 'PROPOSED').length
  const summary = [
    `${t('map.facilities', { count: facilities.length })}: ${(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const)
      .filter((l) => counts[l])
      .map((l) => `${counts[l]} ${t(`risk.${l}`)}`)
      .join(', ')}`,
    ...facilities
      .filter((f) => f.label)
      .sort((a, b) => String(a.label).localeCompare(String(b.label)))
      .map((f) =>
        t('map.labelled', {
          label: f.label,
          name: f.name,
          level: f.worst_level ? t(`risk.${f.worst_level}`) : t('map.noRisk'),
        }),
      ),
    moving ? t('map.moving', { count: moving }) : '',
    proposed ? t('map.proposed', { count: proposed }) : '',
  ]
    .filter(Boolean)
    .join('. ')

  const letterIcons = useMemo(() => {
    const m = new Map<number, ReturnType<typeof divIcon>>()
    facilities.forEach((f) => {
      if (f.label)
        m.set(
          f.id,
          divIcon({ className: 'mr-map-letter', html: escapeHtml(f.label), iconSize: [18, 18], iconAnchor: [-8, 9] }),
        )
    })
    return m
  }, [facilities])

  const showArcs = phase !== 'markers'
  const introClasses = phase !== 'live'

  return (
    <div className={cn('relative isolate overflow-hidden rounded-xl', className)} style={{ height }}>
      <p className="sr-only">{`${label}. ${summary}.`}</p>
      <MapContainer center={center} zoom={10} scrollWheelZoom={false} className="h-full w-full" attributionControl>
        <MapA11yName label={label} />
        <TileLayer url={TILE_URL} attribution={ATTRIBUTION} maxZoom={19} className="mr-map-tiles" />
        <FitBounds points={points} />
        {showArcs &&
          arcs.map((a) =>
            drawing[String(a.id)] ? (
              <DrawnArc
                key={`draw-${a.id}-${a.status}`}
                arc={a}
                delayMs={drawing[String(a.id)].delayMs}
                durationMs={drawing[String(a.id)].durationMs}
                onDone={() => finishDraw(a)}
              />
            ) : (
              <Polyline
                key={`arc-${a.id}-${a.status}`}
                ref={(layer) => {
                  if (layer) arcLayers.current.set(String(a.id), { layer, arc: a })
                  else arcLayers.current.delete(String(a.id))
                }}
                positions={bezierArc(a.from, a.to)}
                // className / interactive only take effect when the layer is created (react-leaflet applies
                // pathOptions through setStyle, which ignores both), so they are direct props.
                className={arcClass(a.status)}
                interactive={false}
                pathOptions={arcOptions(a.status)}
              />
            ),
          )}
        {showArcs &&
          arcs
            .filter((a) => !drawing[String(a.id)])
            .map((a) => <ArcChevron key={`chev-${a.id}-${a.status}`} arc={a} />)}
        {phase === 'live' &&
          facilities
            .filter((f) => f.worst_level === 'CRITICAL')
            .map((f) => (
              <CircleMarker
                key={`pulse-${f.id}`}
                center={[f.lat, f.lon]}
                radius={markerRadius(f)}
                className="mr-pulse"
                interactive={false}
                pathOptions={{ fill: false }}
              />
            ))}
        {facilities.map((f) => (
          <CircleMarker
            key={`m-${f.id}-${f.worst_level ?? 'NONE'}-${selectedId === f.id}`}
            ref={(layer) => {
              if (layer) markerLayers.current.set(f.id, layer)
              else markerLayers.current.delete(f.id)
            }}
            center={[f.lat, f.lon]}
            radius={markerRadius(f)}
            className={cn(
              'mr-marker',
              `mr-marker--${f.worst_level ?? 'NONE'}`,
              selectedId === f.id && 'mr-marker--selected',
              introClasses && `mr-marker--intro mr-in-${f.worst_level ?? 'NONE'}`,
            )}
            eventHandlers={onSelect ? { click: () => onSelect(f.id) } : undefined}
          >
            <Tooltip className="mr-map-tooltip" direction="top" offset={[0, -8]}>
              <span className="font-semibold">
                {f.label ? `${f.label} · ` : ''}
                {f.name}
              </span>
              <br />
              <span>{f.worst_level ? t(`risk.${f.worst_level}`) : t('map.noRisk')}</span>
            </Tooltip>
          </CircleMarker>
        ))}
        {facilities
          .filter((f) => f.label && letterIcons.get(f.id))
          .map((f) => (
            <Marker
              key={`letter-${f.id}`}
              position={[f.lat, f.lon]}
              icon={letterIcons.get(f.id)!}
              interactive={false}
              keyboard={false}
            />
          ))}
        {(pings ?? []).map((p) => {
          const f = facilities.find((x) => x.id === p.id)
          if (!f) return null
          return (
            <CircleMarker
              key={`ping-${p.id}-${p.level}`}
              center={[f.lat, f.lon]}
              radius={12}
              className={`mr-ping mr-ping--${p.level}`}
              interactive={false}
              pathOptions={{ fill: false }}
            />
          )
        })}
        {lands.map((l) => (
          <CircleMarker
            key={l.key}
            center={l.at}
            radius={9}
            className="mr-land"
            interactive={false}
            pathOptions={{ fill: false }}
          />
        ))}
        {focused && (
          <CircleMarker
            key={`locate-${focused.id}`}
            center={[focused.lat, focused.lon]}
            radius={16}
            className="mr-locate"
            interactive={false}
            pathOptions={{ fill: false }}
          />
        )}
      </MapContainer>
      {caption && (
        <p
          role="status"
          className="absolute top-3 left-1/2 z-[1000] inline-flex -translate-x-1/2 animate-slide-up items-center gap-1.5 rounded-full border border-brand/40 bg-surface/95 px-3 py-1.5 text-xs font-semibold text-brand-ink shadow-pop"
        >
          <Truck className="size-3.5" aria-hidden />
          {caption.text}
        </p>
      )}
      {children}
    </div>
  )
}

export default NetworkMap
