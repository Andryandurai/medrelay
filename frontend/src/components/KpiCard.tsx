// KpiCard: count-up number with label, hint and icon (plan 8.1). The value ALWAYS comes from the API.
// Props: label, value (number|null|undefined), format? (n -> string; default formatNumber), hint?, icon? (lucide),
// loading?, tone? ('brand'|'critical'|'high'|'medium'|'low' - use a risk tone only when the KPI is a risk), to? (link),
// className.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { LucideIcon } from 'lucide-react'
import { formatNumber } from '@/lib/format'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { Skeleton } from './ui/skeleton'

/** Animates from the previous value to `target` (600 ms ease-out); instant with reduced motion. */
export function useCountUp(target: number | null | undefined, durationMs = 600): number | null {
  const [v, setV] = useState<number | null>(typeof target === 'number' ? 0 : null)
  const fromRef = useRef(0)
  useEffect(() => {
    if (typeof target !== 'number' || !Number.isFinite(target)) {
      setV(null)
      return
    }
    if (prefersReducedMotion() || typeof requestAnimationFrame === 'undefined') {
      fromRef.current = target
      setV(target)
      return
    }
    const from = fromRef.current
    const start = performance.now()
    let raf = 0
    const tick = (now: number) => {
      const p = Math.min((now - start) / durationMs, 1)
      const eased = 1 - Math.pow(1 - p, 3)
      setV(from + (target - from) * eased)
      if (p < 1) raf = requestAnimationFrame(tick)
      else fromRef.current = target
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [target, durationMs])
  return v
}

const toneIcon = {
  brand: 'bg-brand-soft text-brand-ink',
  critical: 'bg-critical-soft text-critical-fg',
  high: 'bg-high-soft text-high-fg',
  medium: 'bg-medium-soft text-medium-fg',
  low: 'bg-low-soft text-low-fg',
}

export function KpiCard({
  label,
  value,
  format = (n) => formatNumber(n),
  hint,
  icon: Icon,
  loading,
  tone = 'brand',
  to,
  className,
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
}) {
  const animated = useCountUp(loading ? null : value)
  const isInt = typeof value === 'number' && Number.isInteger(value)
  const shown = animated === null ? '—' : format(isInt ? Math.round(animated) : animated)
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium text-muted">{label}</p>
        {Icon && (
          <span className={cn('inline-flex size-9 shrink-0 items-center justify-center rounded-lg', toneIcon[tone])}>
            <Icon className="size-5" aria-hidden />
          </span>
        )}
      </div>
      {loading ? (
        <Skeleton className="mt-2 h-9 w-24" />
      ) : (
        <p className="mt-1 text-[1.75rem] leading-9 font-semibold tracking-tight tabular-nums" aria-live="polite">
          <span className="sr-only">{typeof value === 'number' ? format(value) : '—'}</span>
          <span aria-hidden>{shown}</span>
        </p>
      )}
      {hint && <p className="mt-1 text-xs text-subtle">{hint}</p>}
    </>
  )
  const cls = cn(
    'block rounded-xl border border-line bg-surface p-4 shadow-card',
    to && 'transition-colors duration-150 hover:border-brand/50 hover:bg-surface-2/50',
    className,
  )
  return to ? (
    <Link to={to} className={cls}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}
