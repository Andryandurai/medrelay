// RiskChip: a risk level shown as colour + icon + TEXT label (never colour alone, plan 8.1).
// Props: level: Level | null | undefined (null -> neutral "NO DATA"), size? ('sm'|'md'), className, hideIcon?.
// Also exports levelTone (Badge tone), levelIcon and levelRank helpers for pages.
import { useTranslation } from 'react-i18next'
import { CircleAlert, CircleCheck, CircleDashed, OctagonAlert, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { Level } from '@/api/types'
import { cn } from '@/lib/utils'

export const levelIcon: Record<Level, LucideIcon> = {
  CRITICAL: OctagonAlert,
  HIGH: TriangleAlert,
  MEDIUM: CircleAlert,
  LOW: CircleCheck,
}

export const levelTone: Record<Level, 'critical' | 'high' | 'medium' | 'low'> = {
  CRITICAL: 'critical',
  HIGH: 'high',
  MEDIUM: 'medium',
  LOW: 'low',
}

/** Sort rank: CRITICAL=0 ... LOW=3, none=4. */
export function levelRank(level: Level | null | undefined): number {
  return level ? { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 }[level] : 4
}

const chipClass: Record<Level, string> = {
  CRITICAL: 'bg-critical-soft text-critical-fg ring-critical/30',
  HIGH: 'bg-high-soft text-high-fg ring-high/30',
  MEDIUM: 'bg-medium-soft text-medium-fg ring-medium/30',
  LOW: 'bg-low-soft text-low-fg ring-low/30',
}

export function isLevel(v: unknown): v is Level {
  return v === 'CRITICAL' || v === 'HIGH' || v === 'MEDIUM' || v === 'LOW'
}

export function RiskChip({
  level,
  size = 'md',
  className,
  hideIcon,
}: {
  level: Level | string | null | undefined
  size?: 'sm' | 'md'
  className?: string
  hideIcon?: boolean
}) {
  const { t } = useTranslation()
  const known = isLevel(level) ? level : null
  const Icon = known ? levelIcon[known] : CircleDashed
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full font-semibold tracking-wide whitespace-nowrap ring-1 ring-inset',
        size === 'sm' ? 'px-1.5 py-0 text-[11px] leading-5' : 'px-2 py-0.5 text-xs leading-5',
        known ? chipClass[known] : 'bg-surface-2 text-muted ring-line-strong',
        className,
      )}
    >
      {!hideIcon && <Icon className={size === 'sm' ? 'size-3' : 'size-3.5'} aria-hidden strokeWidth={2.5} />}
      {known ? t(`risk.${known}`) : t('risk.none')}
    </span>
  )
}
