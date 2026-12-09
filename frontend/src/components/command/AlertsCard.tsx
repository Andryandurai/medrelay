// AlertsCard (Command Centre): the signed-in user's recent alerts (GET /alerts?limit=), shown instead of the AI
// briefing for roles without briefing:read (e.g. pharmacists: "own stock and alerts", plan Section 9).
// Each alert shows its severity (RiskChip), message and simulated date; clicking opens the related screen
// (alertHref from the shared AlertsBell) and marks it read.
// Props: limit? (default 8), className.
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { BellRing } from 'lucide-react'
import { useAlerts, useMarkAlertRead } from '@/api/hooks'
import { alertHref } from '@/components/layout/AlertsBell'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import './strings'

export function AlertsCard({ limit = 8, className }: { limit?: number; className?: string }) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const q = useAlerts({ limit })
  const markRead = useMarkAlertRead()
  const items = q.data ?? []
  return (
    <SectionCard
      title={t('command.alertsTitle')}
      icon={BellRing}
      description={t('command.alertsDesc')}
      className={className}
      bodyClassName="xl:max-h-[440px] xl:overflow-y-auto"
    >
      {q.isLoading ? (
        <SkeletonText lines={5} />
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState compact icon={BellRing} title={t('topbar.noAlerts')} />
      ) : (
        <ul className="space-y-2">
          {items.map((a) => {
            const href = alertHref(a)
            return (
              <li key={a.id}>
                <button
                  type="button"
                  disabled={!href}
                  onClick={() => {
                    if (!a.read) markRead.mutate(a.id)
                    if (href) navigate(href)
                  }}
                  className={cn(
                    'w-full rounded-lg border border-line p-3 text-left',
                    href && 'hover:border-brand/50 hover:bg-surface-2/60',
                    !a.read && 'border-l-4 border-l-brand',
                  )}
                >
                  <span className="flex items-start justify-between gap-2">
                    <span className="text-sm leading-5">{a.message}</span>
                    <RiskChip level={a.severity} size="sm" />
                  </span>
                  <span className="mt-1 block text-xs text-subtle tabular-nums">
                    {formatShortDate(a.created_sim_date, i18n.language)}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </SectionCard>
  )
}
