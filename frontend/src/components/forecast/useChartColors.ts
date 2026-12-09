// Resolves the design-token CSS variables to concrete colours for SVG chart marks (Recharts), and
// re-reads them when the theme (light/dark) changes. Falls back to the light tokens when CSS is absent (tests).
import { useEffect, useState } from 'react'
import { useUi } from '@/stores/ui'

export type ChartColors = {
  brand: string
  brandSoft: string
  ink: string
  muted: string
  subtle: string
  line: string
  surface: string
  critical: string
  criticalFg: string
  high: string
}

const FALLBACK: ChartColors = {
  brand: '#0f766e',
  brandSoft: '#e3f3f1',
  ink: '#0f172a',
  muted: '#475569',
  subtle: '#64748b',
  line: '#e2e8f0',
  surface: '#ffffff',
  critical: '#c81e3a',
  criticalFg: '#a3172f',
  high: '#e2582b',
}

const VARS: Record<keyof ChartColors, string> = {
  brand: '--mr-brand',
  brandSoft: '--mr-brand-soft',
  ink: '--mr-ink',
  muted: '--mr-muted',
  subtle: '--mr-subtle',
  line: '--mr-border',
  surface: '--mr-surface',
  critical: '--mr-critical',
  criticalFg: '--mr-critical-fg',
  high: '--mr-high',
}

export function readChartColors(): ChartColors {
  if (typeof window === 'undefined' || typeof getComputedStyle === 'undefined') return FALLBACK
  const cs = getComputedStyle(document.documentElement)
  const out = { ...FALLBACK }
  for (const k of Object.keys(VARS) as (keyof ChartColors)[]) {
    const v = cs.getPropertyValue(VARS[k]).trim()
    if (v) out[k] = v
  }
  return out
}

export function useChartColors(): ChartColors {
  const theme = useUi((s) => s.theme)
  const [colors, setColors] = useState<ChartColors>(readChartColors)
  useEffect(() => {
    // The theme class is applied in an effect; read on the next frame so the new variables are live.
    if (typeof requestAnimationFrame === 'undefined') {
      setColors(readChartColors())
      return
    }
    const id = requestAnimationFrame(() => setColors(readChartColors()))
    return () => cancelAnimationFrame(id)
  }, [theme])
  return colors
}
