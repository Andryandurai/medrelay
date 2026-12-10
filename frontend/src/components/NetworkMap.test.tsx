// NetworkMap: reduced-motion final frame and the once-per-session intro. react-leaflet is replaced by plain
// elements (jsdom has no SVG layout), which record the className and point count each layer would get.
import { act, render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-leaflet', () => {
  const cls = (p: { className?: string }) => p.className ?? ''
  return {
    MapContainer: ({ children }: { children?: ReactNode }) => <div data-testid="map">{children}</div>,
    TileLayer: () => null,
    Tooltip: () => null,
    useMap: () => ({
      project: (ll: [number, number]) => ({ x: ll[1], y: -ll[0] }),
      setView() {},
      fitBounds() {},
      getContainer: () => document.createElement('div'),
    }),
    Polyline: (p: { className?: string; positions: unknown[] }) => (
      <i data-kind="polyline" className={cls(p)} data-points={p.positions.length} />
    ),
    CircleMarker: (p: { className?: string; radius: number }) => (
      <i data-kind="circle" className={cls(p)} data-radius={p.radius} />
    ),
    Marker: (p: { icon: { options: { className?: string; html?: string } } }) => (
      <i data-kind="marker" className={p.icon.options.className} data-html={p.icon.options.html} />
    ),
  }
})

import { bezierArc, bezierPoint, NetworkMap, type MapArc, type MapFacility } from './NetworkMap'

const facilities: MapFacility[] = [
  { id: 1, name: 'Jasmine Hill District HQ Hospital', lat: 11.1, lon: 78.1, worst_level: 'CRITICAL', label: 'A' },
  { id: 2, name: 'Facility B', lat: 11.2, lon: 78.3, worst_level: 'LOW', label: 'B' },
  { id: 3, name: 'Warehouse', lat: 11.0, lon: 78.0, worst_level: null, type: 'WAREHOUSE' },
]
const arcs: MapArc[] = [
  { id: 7, from: { lat: 11.2, lon: 78.3 }, to: { lat: 11.1, lon: 78.1 }, status: 'PROPOSED' },
  { id: 8, from: { lat: 11.0, lon: 78.0 }, to: { lat: 11.1, lon: 78.1 }, status: 'IN_TRANSIT' },
]

function mockReducedMotion(on: boolean) {
  vi.spyOn(window, 'matchMedia').mockImplementation(
    (q: string) =>
      ({
        matches: on && q.includes('reduce'),
        media: q,
        addEventListener() {},
        removeEventListener() {},
        addListener() {},
        removeListener() {},
        onchange: null,
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  )
}

describe('NetworkMap', () => {
  beforeEach(() => sessionStorage.clear())
  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('renders the final frame at once under reduced motion', () => {
    mockReducedMotion(true)
    const { container } = render(<NetworkMap facilities={facilities} arcs={arcs} intro />)
    const lines = container.querySelectorAll('[data-kind="polyline"]')
    expect(lines).toHaveLength(2)
    lines.forEach((l) => expect(l.getAttribute('data-points')).toBe(String(bezierArc(arcs[0].from, arcs[0].to).length)))
    expect(container.querySelector('.mr-arc-head')).toBeNull()
    expect(container.querySelectorAll('.mr-pulse')).toHaveLength(1)
    expect(container.querySelectorAll('.mr-marker')).toHaveLength(3)
    expect(container.querySelector('.mr-marker--intro')).toBeNull()
    // PROPOSED arcs are static; moving arcs flow; each has a direction chevron
    expect(lines[0].className).not.toContain('mr-arc--animated')
    expect(lines[1].className).toContain('mr-arc--animated')
    expect(container.querySelectorAll('.mr-arc-chevron')).toHaveLength(2)
    expect(container.querySelectorAll('.mr-arc-chevron--proposed')).toHaveLength(1)
    // the chevron turns with an SVG transform attribute: no inline style, so the CSP needs no style-src-attr
    container.querySelectorAll('.mr-arc-chevron').forEach((c) => {
      expect(c.getAttribute('data-html')).toMatch(/<g transform="rotate\(-?\d+ 6 6\)">/)
      expect(c.getAttribute('data-html')).not.toContain('style=')
    })
    // letter badges never use .mr-marker
    expect(container.querySelectorAll('.mr-map-letter')).toHaveLength(2)
    // size hierarchy: CRITICAL 10, others 8, warehouse 11
    const radii = [...container.querySelectorAll('.mr-marker')].map((m) => m.getAttribute('data-radius'))
    expect(radii).toEqual(['10', '8', '11'])
  })

  it('plays no intro when the session flag is set', () => {
    mockReducedMotion(false)
    sessionStorage.setItem('mr-pulse-intro', '1')
    const { container } = render(<NetworkMap facilities={facilities} arcs={arcs} intro />)
    expect(container.querySelector('.mr-marker--intro')).toBeNull()
    expect(container.querySelectorAll('.mr-pulse')).toHaveLength(1)
  })

  it('lands markers first, then arcs, then the pulse, and sets the session flag', () => {
    mockReducedMotion(false)
    vi.useFakeTimers()
    const { container } = render(<NetworkMap facilities={facilities} arcs={arcs} intro />)
    expect(container.querySelectorAll('.mr-marker--intro')).toHaveLength(3)
    expect(container.querySelector('.mr-in-CRITICAL')).not.toBeNull()
    expect(container.querySelector('[data-kind="polyline"]')).toBeNull()
    expect(container.querySelector('.mr-pulse')).toBeNull()
    act(() => {
      vi.advanceTimersByTime(2200)
    })
    expect(container.querySelector('.mr-pulse')).not.toBeNull()
    expect(sessionStorage.getItem('mr-pulse-intro')).toBe('1')
  })

  it('puts the chevron point on the same curve as the arc', () => {
    const pts = bezierArc(arcs[0].from, arcs[0].to, 0.22, 2)
    expect(bezierPoint(arcs[0].from, arcs[0].to, 0.5)).toEqual(pts[1])
  })
})
