// Tiny SVG chart helpers shared by the Models / Impact / Methodology panels (no chart package needed for
// these small, fixed-size charts). All charts draw in a viewBox and scale with `w-full h-auto`.

/** Linear scale: maps [d0, d1] to [r0, r1]. */
export function scale(d0: number, d1: number, r0: number, r1: number) {
  const span = d1 - d0 || 1
  return (v: number) => r0 + ((v - d0) / span) * (r1 - r0)
}

/** "M x y L x y ..." through the points, skipping non-finite values (a gap starts a new segment). */
export function linePath(points: [number, number][]): string {
  let d = ''
  let pen = false
  for (const [x, y] of points) {
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      pen = false
      continue
    }
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)} `
    pen = true
  }
  return d.trim()
}

/** Closed band polygon between a lower and an upper series sharing x values. */
export function bandPath(xs: number[], lo: number[], hi: number[]): string {
  if (!xs.length) return ''
  const top = xs.map((x, i) => `${x.toFixed(1)} ${hi[i].toFixed(1)}`)
  const bottom = xs.map((x, i) => `${x.toFixed(1)} ${lo[i].toFixed(1)}`).reverse()
  return `M${top.join(' L')} L${bottom.join(' L')} Z`
}

/** A "nice" upper bound for an axis (1, 2, 2.5, 5 x 10^k). */
export function niceMax(v: number): number {
  if (!Number.isFinite(v) || v <= 0) return 1
  const e = Math.pow(10, Math.floor(Math.log10(v)))
  for (const m of [1, 2, 2.5, 5, 10]) if (v <= m * e) return m * e
  return 10 * e
}

export const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** Chart colours (tokens only; risk colours are never used for these neutral measures). */
export const CHART_COLORS = {
  brand: 'var(--mr-brand)',
  brandInk: 'var(--mr-brand-ink)',
  brandSoft: 'var(--mr-brand-soft)',
  ink: 'var(--mr-ink)',
  muted: 'var(--mr-muted)',
  subtle: 'var(--mr-subtle)',
  line: 'var(--mr-border)',
  lineStrong: 'var(--mr-border-strong)',
  surface: 'var(--mr-surface)',
  baseline: 'color-mix(in srgb, var(--mr-subtle) 38%, var(--mr-surface))',
} as const
