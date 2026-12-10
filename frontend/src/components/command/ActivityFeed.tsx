// ActivityFeed (Command Centre): engine runs and audited actions from GET /dashboard/summary (activity).
// Props: limit? (default 12), className.
import { useTranslation } from 'react-i18next'
import { Cpu, History, UserCheck } from 'lucide-react'
import { useDashboardSummary } from '@/api/hooks'
import { SectionCard } from '@/components/SectionCard'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { utcTs } from '@/components/data/time'
import { formatDateTime, formatShortDate } from '@/lib/format'
import './strings'

export function ActivityFeed({ limit = 12, className }: { limit?: number; className?: string }) {
  const { t, i18n } = useTranslation()
  const q = useDashboardSummary()
  const items = (q.data?.activity ?? []).slice(0, limit)
  return (
    <SectionCard
      title={t('command.activityTitle')}
      icon={History}
      description={t('command.activityDesc')}
      className={className}
    >
      {q.isLoading ? (
        <SkeletonText lines={6} />
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState compact icon={History} title={t('command.activityEmpty')} />
      ) : (
        <ol className="relative space-y-3 border-l border-line pl-4">
          {items.map((a, i) => {
            const Icon = a.kind === 'ENGINE' ? Cpu : UserCheck
            return (
              <li key={`${a.ts}-${i}`} className="relative">
                <span className="absolute top-0.5 -left-[25px] inline-flex size-[18px] items-center justify-center rounded-full bg-surface ring-1 ring-line">
                  <Icon className="size-3 text-brand" aria-hidden />
                </span>
                <p className="text-sm leading-5">{a.text}</p>
                <p className="mt-0.5 text-xs text-subtle">
                  <span className="font-medium">{a.kind === 'ENGINE' ? t('command.engine') : t('command.audit')}</span>
                  {' · '}
                  <span className="tabular-nums">{formatShortDate(a.sim_date, i18n.language)}</span>
                  <span className="sr-only"> ({formatDateTime(utcTs(a.ts), i18n.language)})</span>
                </p>
              </li>
            )
          })}
        </ol>
      )}
    </SectionCard>
  )
}
