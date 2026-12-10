// KpiCard: count-up number with label, hint and icon. The value ALWAYS comes from the API.
// Props: label, value (number|null|undefined), format? (n -> string; default formatNumber), hint?,
//   icon? (lucide), loading?, tone? ('neutral' default | 'brand' | 'critical' | 'high' | 'medium' | 'low'; a risk
//   tone only for the metric that IS that risk, 2.4), to? (link; shows an ArrowUpRight), className,
//   memoryKey? (remember the last shown value per key for this session: the first visit counts up from 0, later
//   visits render the final value at once unless the API value changed),
//   enterDelayMs? (animate-slide-up with this delay; the count-up starts 80 ms after it),
//   trend? ('risk' | 'neutral': when the value changes after its first settled value the card flashes once
//   (risk up: critical, risk down: low, neutral: brand) and shows an inline Delta ↑/↓ n).
// Exports: useCountUp(target, durationMs = 800, delayMs = 0), useDelta(value), Delta({ delta, trend, showText? }).
// Layout: label clamps to 2 lines with a fixed 2-line height, so values in a row share one baseline.
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, ArrowUpRight, type LucideIcon } from 'lucide-react'
import { formatNumber } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { Skeleton } from './ui/skeleton'

/** Animates from the previous value to `target` (cubic ease-out); instant with reduced motion. */
export function useCountUp(
  target: number | null | undefined,
  durationMs = 800,
  delayMs = 0,
  startFrom?: number,
  onDone?: (v: number) => void,
): number | null {
  const [v, setV] = useState<number | null>(typeof target === 'number' ? (startFrom ?? 0) : null)
  const fromRef = useRef(startFrom ?? 0)
  const doneRef = useRef(onDone)
  doneRef.current = onDone
  useEffect(() => {
    if (typeof target !== 'number' || !Number.isFinite(target)) {
      setV(null)
      return
    }
    const from = fromRef.current
    if (from === target || prefersReducedMotion() || typeof requestAnimationFrame === 'undefined') {
      fromRef.current = target
      setV(target)
      doneRef.current?.(target)
      return
    }
    let raf = 0
    let start = 0
    const tick = (now: number) => {
      if (!start) start = now
      const p = Math.min((now - start) / durationMs, 1)
      const eased = 1 - Math.pow(1 - p, 3)
      setV(from + (target - from) * eased)
      if (p < 1) raf = requestAnimationFrame(tick)
      else {
        fromRef.current = target
        doneRef.current?.(target)
      }
    }
    const timer = setTimeout(() => {
      raf = requestAnimationFrame(tick)
    }, delayMs)
    return () => {
      clearTimeout(timer)
      cancelAnimationFrame(raf)
    }
  }, [target, durationMs, delayMs])
  return v
}

/** Change since the previous settled value (null until the value changes once). */
export function useDelta(value: number | null | undefined): number | null {
  const prev = useRef<number | null>(null)
  const [delta, setDelta] = useState<number | null>(null)
  useEffect(() => {
    if (typeof value !== 'number') return
    if (prev.current !== null && prev.current !== value) setDelta(value - prev.current)
    prev.current = value
  }, [value])
  return delta
}

/** ↑/↓ |n| with a screen-reader sentence. Risk: up = critical, down = low. Neutral: muted. */
export function Delta({
  delta,
  trend = 'risk',
  showText,
  className,
}: {
  delta: number | null | undefined
  trend?: 'risk' | 'neutral'
  showText?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  if (!delta) return null
  const up = delta > 0
  const Icon = up ? ArrowUp : ArrowDown
  const n = formatNumber(Math.abs(delta))
  const tone = trend === 'neutral' ? 'text-muted' : up ? 'text-critical-fg' : 'text-low-fg'
  return (
    <span
      className={cn(
        'inline-flex items-center gap-0.5 text-sm font-semibold tracking-normal tabular-nums',
        tone,
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      <span aria-hidden>{n}</span>
      {showText && (
        <span aria-hidden className="ml-1 text-xs font-medium">
          {t('kpi.sinceLast')}
        </span>
      )}
      <span className="sr-only">{t(up ? 'kpi.deltaUp' : 'kpi.deltaDown', { n })}</span>
    </span>
  )
}

const toneIcon = {
  neutral: 'bg-surface-2 text-muted',
  brand: 'bg-brand-soft text-brand-ink',
  critical: 'bg-critical-soft text-critical-fg',
  high: 'bg-high-soft text-high-fg',
  medium: 'bg-medium-soft text-medium-fg',
  low: 'bg-low-soft text-low-fg',
}

/** Label of a linked card: the ArrowUpRight stays glued to the last word, so it never wraps onto a line alone. */
function LinkLabel({ label }: { label: ReactNode }) {
  const arrow = (
    <ArrowUpRight
      className="ml-1 inline-block size-4 align-[-3px] text-subtle transition-colors duration-150 group-hover:text-brand-ink"
      aria-hidden
    />
  )
  if (typeof label !== 'string') {
    return (
      <>
        {label}
        {arrow}
      </>
    )
  }
  const cut = label.trimEnd().lastIndexOf(' ')
  return (
    <>
      {cut > 0 ? label.slice(0, cut + 1) : ''}
      <span className="whitespace-nowrap">
        {cut > 0 ? label.slice(cut + 1) : label}
        {arrow}
      </span>
    </>
  )
}

/** Last value shown per memoryKey (this browser session; survives route changes). */
const lastShown = new Map<string, number>()

export function KpiCard({
  label,
  value,
  format = (n) => formatNumber(n),
  hint,
  icon: Icon,
  loading,
  tone = 'neutral',
  to,
  className,
  memoryKey,
  enterDelayMs,
  trend,
}: {
  label: ReactNode
  value: number | null | undefined
  format?: (n: number) => string
  hint?: ReactNode
  icon?: LucideIcon
  loading?: boolean
  tone?: keyof typeof toneIcon
  to?: string
  className?: string
  memoryKey?: string
  enterDelayMs?: number
  trend?: 'risk' | 'neutral'
}) {
  const [startFrom] = useState(() => (memoryKey ? lastShown.get(memoryKey) : undefined))
  const animated = useCountUp(loading ? null : value, 800, (enterDelayMs ?? 0) + 80, startFrom, (v) => {
    if (memoryKey) lastShown.set(memoryKey, v)
  })
  const settled = loading ? undefined : value
  const delta = useDelta(trend ? settled : undefined)

  // Change flash: once per change after the first settled value.
  const [flash, setFlash] = useState<string | null>(null)
  const firstRef = useRef<number | null>(null)
  useEffect(() => {
    if (!trend || typeof settled !== 'number') return
    const prev = firstRef.current
    firstRef.current = settled
    if (prev === null || prev === settled) return
    const color = trend === 'neutral' ? 'var(--mr-brand)' : settled > prev ? 'var(--mr-critical)' : 'var(--mr-low)'
    setFlash(color)
    const timer = setTimeout(() => setFlash(null), 1200)
    return () => clearTimeout(timer)
  }, [settled, trend])

  // Drop the entrance class once it has played, so a later flash (same `animation` property) never replays it.
  const [entering, setEntering] = useState(enterDelayMs !== undefined)
  useEffect(() => {
    if (!entering) return
    const timer = setTimeout(() => setEntering(false), (enterDelayMs ?? 0) + 260)
    return () => clearTimeout(timer)
  }, [entering, enterDelayMs])

  const isInt = typeof value === 'number' && Number.isInteger(value)
  const shown = animated === null ? '—' : format(isInt ? Math.round(animated) : animated)
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className="line-clamp-2 min-h-[2.25rem] min-w-0 text-[13px] leading-[1.125rem] font-medium break-words text-muted">
          {to ? <LinkLabel label={label} /> : label}
        </p>
        {Icon && (
          <span className={cn('inline-flex size-8 shrink-0 items-center justify-center rounded-lg', toneIcon[tone])}>
            <Icon className="size-4.5" aria-hidden />
          </span>
        )}
      </div>
      {loading ? (
        <Skeleton className="mt-2 h-9 w-24" />
      ) : (
        <p className="mt-1 flex items-baseline text-metric tabular-nums" aria-live="polite">
          <span className="sr-only">{typeof value === 'number' ? format(value) : '—'}</span>
          <span aria-hidden>{shown}</span>
          {trend && <Delta delta={delta} trend={trend} className="ml-2" />}
        </p>
      )}
      {hint && <div className="mt-auto line-clamp-2 pt-1 text-xs text-subtle">{hint}</div>}
    </>
  )
  const style: CSSProperties & Record<string, string> = {}
  if (entering) style.animationDelay = `${enterDelayMs}ms`
  if (flash) style['--flash'] = flash
  const cls = cn(
    'group flex min-h-[8.75rem] flex-col rounded-xl border border-line bg-surface p-4 shadow-card',
    to && 'transition-colors duration-150 hover:border-brand/50 hover:bg-surface-2/50',
    entering && 'animate-slide-up',
    !entering && flash && 'mr-flash',
    className,
  )
  return to ? (
    <Link to={to} className={cls} style={style}>
      {body}
    </Link>
  ) : (
    <div className={cls} style={style}>
      {body}
    </div>
  )
}
