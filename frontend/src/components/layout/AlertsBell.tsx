// AlertsBell: bell with unread count (GET /alerts) and a dropdown list; clicking an alert marks it read and
// opens the related screen. No props.
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Bell } from 'lucide-react'
import { useAlerts, useMarkAlertRead } from '@/api/hooks'
import type { AlertOut } from '@/api/types'
import { formatShortDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import { RiskChip, isLevel } from '../RiskChip'
import { Popover } from '../ui/popover'
import { SkeletonText } from '../ui/skeleton'
import { ErrorState } from '../ui/states'

export function alertHref(a: AlertOut): string | null {
  const type = String(a.subject_type ?? '')
  if (type === 'proposal') return a.subject_id != null ? `/redistribution?proposal=${a.subject_id}` : '/redistribution'
  if (type === 'transfer') return '/transfers'
  if (type === 'expiry')
    return a.subject_id != null ? `/expiry?item=${encodeURIComponent(String(a.subject_id))}` : '/expiry'
  if (type === 'suggestion' || type === 'procurement') return '/procurement'
  if (a.facility && a.medicine) return `/medicine/${a.facility.id}/${a.medicine.id}`
  if (a.facility) return `/facilities/${a.facility.id}`
  return null
}

export function AlertsBell() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const alerts = useAlerts({ limit: 30 })
  const markRead = useMarkAlertRead()
  const unread = (alerts.data ?? []).filter((a) => !a.read).length
  return (
    <Popover
      label={t('topbar.alerts')}
      className="w-[min(24rem,calc(100vw-1.5rem))]"
      trigger={(p) => (
        <button
          type="button"
          {...p}
          aria-label={unread ? t('topbar.unread', { count: unread }) : t('topbar.alerts')}
          className="relative inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink"
        >
          <Bell className="size-5" aria-hidden />
          {unread > 0 && (
            <span className="absolute top-1.5 right-1.5 inline-flex min-w-4.5 items-center justify-center rounded-full bg-critical px-1 text-[10px] leading-4.5 font-bold text-critical-on tabular-nums">
              {unread > 99 ? '99+' : unread}
            </span>
          )}
        </button>
      )}
    >
      {(close) => (
        <div>
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <p className="text-sm font-semibold">{t('topbar.alerts')}</p>
            {unread > 0 && <span className="text-xs text-muted">{t('topbar.unread', { count: unread })}</span>}
          </div>
          <div className="max-h-[60vh] overflow-y-auto">
            {alerts.isLoading ? (
              <SkeletonText lines={4} className="p-4" />
            ) : alerts.isError ? (
              <ErrorState compact error={alerts.error} onRetry={() => alerts.refetch()} />
            ) : !alerts.data?.length ? (
              <p className="p-6 text-center text-sm text-muted">{t('topbar.noAlerts')}</p>
            ) : (
              <ul>
                {alerts.data.map((a) => (
                  <li key={a.id} className="border-b border-line last:border-0">
                    <button
                      type="button"
                      className={cn(
                        'flex w-full gap-3 px-4 py-3 text-left hover:bg-surface-2',
                        !a.read && 'bg-brand-soft/40',
                      )}
                      onClick={() => {
                        if (!a.read) markRead.mutate(a.id)
                        const href = alertHref(a)
                        close()
                        if (href) navigate(href)
                      }}
                    >
                      <span
                        aria-hidden
                        className={cn('mt-1.5 size-2 shrink-0 rounded-full', a.read ? 'bg-transparent' : 'bg-brand')}
                      />
                      {!a.read && <span className="sr-only">{t('topbar.unreadItem')}: </span>}
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                          {isLevel(a.severity) && <RiskChip level={a.severity} size="sm" />}
                          <span className="text-xs text-subtle">
                            {formatShortDate(a.created_sim_date, i18n.language)}
                          </span>
                        </span>
                        <span className="mt-1 block text-sm text-ink">{a.message}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Popover>
  )
}
