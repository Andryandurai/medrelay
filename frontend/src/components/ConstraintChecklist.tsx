// ConstraintChecklist: tick/cross list of safety checks (donor safety stock, shelf life, cold chain, ...).
// Props: checks: {key?, label, passed, detail?}[] (API Check[] fits), loading?, title? (default "Constraint checks"),
// showSummary? (default true), className.
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleX } from 'lucide-react'
import { cn } from '@/lib/utils'
import { SkeletonText } from './ui/skeleton'

export type ChecklistItem = { key?: string; label: string; passed: boolean; detail?: string | null }

export function ConstraintChecklist({
  checks,
  loading,
  title,
  showSummary = true,
  className,
}: {
  checks: ChecklistItem[] | undefined
  loading?: boolean
  title?: string
  showSummary?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  const failed = (checks ?? []).filter((c) => !c.passed).length
  return (
    <section className={cn('space-y-2', className)} aria-label={title ?? t('checks.title')}>
      {(title !== '' || showSummary) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {title !== '' && <h3 className="text-sm font-semibold">{title ?? t('checks.title')}</h3>}
          {showSummary && checks && !loading && (
            <span className={cn('text-xs font-semibold', failed ? 'text-critical-fg' : 'text-low-fg')} aria-live="polite">
              {failed ? t('checks.failed', { count: failed }) : t('checks.allPassed')}
            </span>
          )}
        </div>
      )}
      {loading && !checks ? (
        <SkeletonText lines={4} />
      ) : (
        <ul className="space-y-1.5">
          {(checks ?? []).map((c, i) => (
            <li
              key={c.key ?? i}
              className={cn(
                'flex items-start gap-2.5 rounded-lg px-2.5 py-2 text-sm',
                c.passed ? 'bg-surface-2/60' : 'bg-critical-soft',
              )}
            >
              {c.passed ? (
                <CircleCheck className="mt-0.5 size-4.5 shrink-0 text-low" aria-hidden />
              ) : (
                <CircleX className="mt-0.5 size-4.5 shrink-0 text-critical" aria-hidden />
              )}
              <div className="min-w-0">
                <p className={cn('font-medium', !c.passed && 'text-critical-fg')}>
                  <span className="sr-only">{c.passed ? t('checks.passed') : t('checks.failedLabel')}: </span>
                  {c.label}
                </p>
                {c.detail && <p className="text-xs text-muted">{c.detail}</p>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
