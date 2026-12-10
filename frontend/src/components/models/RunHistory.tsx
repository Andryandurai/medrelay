// RunHistory: engine run history (GET /engine/runs) as an expandable list; each row shows status, trigger, sim date,
// duration and the number of steps, and expands to the step-timing bars. Props: limit? (default 20), className.
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'
import '@/components/sim/i18n'
import { useEngineRuns } from '@/api/hooks'
import { EngineRunSteps, formatRunDuration, RunStatusBadge } from '@/components/sim/EngineRunSteps'
import { SkeletonTable } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { utcTs } from '@/components/data/time'
import { formatDate, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

export function RunHistory({ limit = 20, className }: { limit?: number; className?: string }) {
  const { t, i18n } = useTranslation()
  const runs = useEngineRuns(limit)
  const [open, setOpen] = useState<string | null>(null)
  const base = useId()

  if (runs.isLoading) return <SkeletonTable rows={5} cols={5} />
  if (runs.isError) return <ErrorState compact error={runs.error} onRetry={() => runs.refetch()} />
  if (!runs.data?.length) return <EmptyState compact title={t('sim.noRuns')} />

  return (
    <ul className={cn('divide-y divide-line', className)}>
      {runs.data.map((r, i) => {
        const expanded = open === r.id || (open === null && i === 0)
        const panelId = `${base}-${i}`
        return (
          <li key={r.id}>
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls={panelId}
              onClick={() => setOpen(expanded ? '' : r.id)}
              className="grid min-h-11 w-full grid-cols-[1.25rem_auto_1fr_auto] items-center gap-x-3 gap-y-1 px-4 py-2 text-left text-sm hover:bg-surface-2/60 sm:grid-cols-[1.25rem_auto_8rem_1fr_6rem_auto]"
            >
              {expanded ? (
                <ChevronDown className="size-4 text-subtle" aria-hidden />
              ) : (
                <ChevronRight className="size-4 text-subtle" aria-hidden />
              )}
              <RunStatusBadge status={r.status} />
              <span className="font-medium tabular-nums">{formatDate(r.sim_date, i18n.language)}</span>
              <span className="hidden truncate text-muted sm:block">
                {r.trigger} · {formatDateTime(utcTs(r.started_at), i18n.language)}
              </span>
              <span className="text-right tabular-nums text-muted">{formatRunDuration(r.duration_ms)}</span>
              <span className="hidden text-xs text-subtle sm:block">{t('run.version', { v: r.engine_version })}</span>
            </button>
            {expanded && (
              <div id={panelId} className="px-4 pt-1 pb-4 sm:pl-12">
                <EngineRunSteps run={r} />
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}
