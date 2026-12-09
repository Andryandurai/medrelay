// CoverRibbon: "days of cover" bar with a lead-time marker (plan 8.1 signature component).
// Props: days_of_cover (number|null; null = no demand -> shows "—"), lead_time_days, level (Level|null),
// max? (scale end in days; default max(2 x lead time, 30)), showLabel? (default true), className.
import { useTranslation } from 'react-i18next'
import type { Level } from '@/api/types'
import { formatDays } from '@/lib/format'
import { cn } from '@/lib/utils'

const fill: Record<Level, string> = {
  CRITICAL: 'bg-critical',
  HIGH: 'bg-high',
  MEDIUM: 'bg-medium',
  LOW: 'bg-low',
}

export function CoverRibbon({
  days_of_cover,
  lead_time_days,
  level,
  max,
  showLabel = true,
  className,
}: {
  days_of_cover: number | null | undefined
  lead_time_days: number | null | undefined
  level?: Level | null
  max?: number
  showLabel?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  const lead = typeof lead_time_days === 'number' ? lead_time_days : null
  const scale = Math.max(max ?? Math.max((lead ?? 0) * 2, 30), 1)
  const doc = typeof days_of_cover === 'number' ? Math.max(days_of_cover, 0) : null
  const pct = doc === null ? 0 : Math.min(doc / scale, 1) * 100
  const leadPct = lead === null ? null : Math.min(lead / scale, 1) * 100
  const label = formatDays(doc)
  const aria = t('cover.aria', { days: label, lead: formatDays(lead) })
  return (
    <div className={cn('flex min-w-32 items-center gap-2', className)} role="img" aria-label={aria} title={aria}>
      <div className="relative h-2.5 flex-1 overflow-visible rounded-full bg-surface-2 ring-1 ring-line ring-inset">
        <div
          className={cn(
            'h-full rounded-full transition-[width] duration-250 ease-out',
            level ? fill[level] : 'bg-brand',
          )}
          style={{ width: `${pct}%` }}
        />
        {leadPct !== null && (
          <span
            aria-hidden
            className="absolute -top-1 -bottom-1 w-0.5 rounded bg-ink"
            style={{ left: `calc(${leadPct}% - 1px)` }}
          />
        )}
      </div>
      {showLabel && <span className="w-16 shrink-0 text-right text-xs font-medium tabular-nums text-ink">{label}</span>}
    </div>
  )
}
