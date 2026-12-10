// EventFeed: newest-first list of simulated days advanced in the Scenario Lab, each with the engine run status and
// the SimEvents the backend returned (STOCKOUT, RECEIPT, EXPIRY_WRITEOFF, TRANSFER_RECEIVED, ...).
// Props: entries (FeedEntry[], newest first), className. FeedEntry = {key, date, run_status, run_ms, events}.
// Type badges are translated (sim.eventType.*, sentence-case fallback for unknown types); the newest
// entry's events fade in with a 40 ms stagger (first 12).
import { useTranslation } from 'react-i18next'
import {
  CalendarDays,
  CircleX,
  Info,
  PackageCheck,
  PackageMinus,
  PackageX,
  Trash2,
  Truck,
  type LucideIcon,
} from 'lucide-react'
import type { EngineRun, SimEvent } from '@/api/types'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { EmptyState } from '@/components/ui/states'
import { formatDate, formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import { formatRunDuration, RunStatusBadge } from './EngineRunSteps'

export type FeedEntry = {
  key: string
  date: string
  run_status: EngineRun['status'] | null
  run_ms: number | null
  events: SimEvent[]
}

function eventMeta(type: string): { icon: LucideIcon; tone: BadgeTone } {
  const t = type.toUpperCase()
  if (t.includes('ERROR') || t.includes('FAIL')) return { icon: CircleX, tone: 'critical' }
  if (t.includes('SHORT')) return { icon: PackageMinus, tone: 'medium' }
  if (t.includes('STOCKOUT')) return { icon: PackageX, tone: 'critical' }
  if (t.includes('EXPIR') || t.includes('WRITEOFF') || t.includes('WRITE_OFF')) return { icon: Trash2, tone: 'high' }
  if (t.includes('TRANSFER')) return { icon: Truck, tone: 'brand' }
  if (t.includes('RECEIPT') || t.includes('RECEIVED')) return { icon: PackageCheck, tone: 'low' }
  return { icon: Info, tone: 'neutral' }
}

const MAX_SHOWN = 12

/** 'EXPIRY_WRITEOFF' -> 'Expiry writeoff' (fallback for event types without a translation). */
function sentenceCase(type: string): string {
  const s = type.replace(/_/g, ' ').toLowerCase()
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function EventFeed({ entries, className }: { entries: FeedEntry[]; className?: string }) {
  const { t, i18n } = useTranslation()
  if (entries.length === 0) {
    return (
      <EmptyState
        compact
        icon={CalendarDays}
        title={t('sim.feed')}
        description={t('sim.feedEmpty')}
        className={className}
      />
    )
  }
  return (
    <ol className={cn('space-y-3', className)} aria-live="polite" aria-relevant="additions">
      {entries.map((e, i) => {
        const multiDay = e.events.some((ev) => ev.date !== e.date)
        return (
          <li key={e.key} className={cn('rounded-lg border border-line p-3', i === 0 && 'animate-slide-up')}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="flex items-center gap-1.5 text-sm font-semibold">
                <CalendarDays className="size-4 text-brand" aria-hidden />
                {formatDate(e.date, i18n.language)}
              </p>
              {e.run_status && (
                <span className="flex items-center gap-1.5 text-xs text-muted">
                  <RunStatusBadge status={e.run_status} />
                  <span className="tabular-nums">{formatRunDuration(e.run_ms)}</span>
                </span>
              )}
            </div>
            {e.events.length === 0 ? (
              <p className="mt-1.5 text-xs text-subtle">{t('sim.noEvents')}</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {e.events.slice(0, MAX_SHOWN).map((ev, j) => {
                  const m = eventMeta(ev.type)
                  const Icon = m.icon
                  return (
                    <li
                      key={j}
                      className={cn('flex items-start gap-2 text-sm', i === 0 && 'animate-fade-in')}
                      style={i === 0 ? { animationDelay: `${j * 40}ms` } : undefined}
                    >
                      <Badge tone={m.tone} className="mt-0.5 shrink-0 text-[11px] font-semibold">
                        <Icon className="size-3" aria-hidden />
                        {t(`sim.eventType.${ev.type}`, { defaultValue: sentenceCase(ev.type) })}
                      </Badge>
                      <span className="min-w-0 break-words">
                        {multiDay && (
                          <span className="mr-1 text-xs text-subtle tabular-nums">
                            {formatShortDate(ev.date, i18n.language)}
                          </span>
                        )}
                        {ev.message}
                      </span>
                    </li>
                  )
                })}
                {e.events.length > MAX_SHOWN && (
                  <li className="text-xs text-subtle">{t('sim.moreEvents', { count: e.events.length - MAX_SHOWN })}</li>
                )}
              </ul>
            )}
          </li>
        )
      })}
    </ol>
  )
}
