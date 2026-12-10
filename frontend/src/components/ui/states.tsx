// Designed empty and error states.
// EmptyState props: title, description?, icon? (lucide component), action? (node), className, compact?.
// ErrorState props: error (any thrown value, shown via ApiError.detail), title?, onRetry?, className, compact?.
//   403 errors render a "no access" message instead of a retry.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Inbox, Lock, RotateCcw, TriangleAlert, type LucideIcon } from 'lucide-react'
import { errorMessage, isApiError } from '@/api/client'
import { cn } from '@/lib/utils'
import { Button } from './button'

export function EmptyState({
  title,
  description,
  icon: Icon = Inbox,
  action,
  className,
  compact,
}: {
  title: ReactNode
  description?: ReactNode
  icon?: LucideIcon
  action?: ReactNode
  className?: string
  compact?: boolean
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center text-center',
        compact ? 'gap-2 p-4' : 'gap-3 p-10',
        className,
      )}
    >
      <span className="inline-flex size-12 items-center justify-center rounded-full bg-brand-soft text-brand-ink">
        <Icon className="size-6" aria-hidden />
      </span>
      <p className="text-base font-semibold">{title}</p>
      {description && <p className="max-w-md text-sm text-muted">{description}</p>}
      {action}
    </div>
  )
}

export function ErrorState({
  error,
  title,
  onRetry,
  className,
  compact,
}: {
  error?: unknown
  title?: ReactNode
  onRetry?: () => void
  className?: string
  compact?: boolean
}) {
  const { t } = useTranslation()
  const forbidden = isApiError(error) && error.status === 403
  const Icon = forbidden ? Lock : TriangleAlert
  return (
    <div
      role="alert"
      className={cn(
        'flex flex-col items-center justify-center text-center',
        compact ? 'gap-2 p-4' : 'gap-3 p-10',
        className,
      )}
    >
      <span className="inline-flex size-12 items-center justify-center rounded-full bg-surface-2 text-muted">
        <Icon className="size-6" aria-hidden />
      </span>
      <p className="text-base font-semibold">{title ?? (forbidden ? t('common.noAccess') : t('common.error'))}</p>
      {error !== undefined && error !== null && (
        <p className="max-w-md text-sm break-words text-muted">{errorMessage(error)}</p>
      )}
      {onRetry && !forbidden && (
        <Button variant="outline" onClick={onRetry}>
          <RotateCcw className="size-4" aria-hidden />
          {t('common.retry')}
        </Button>
      )}
    </div>
  )
}
