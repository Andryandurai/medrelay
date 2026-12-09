// WhyPanel: plain-language "why" for a risk / proposal / expiry row / procurement suggestion.
// Props: subject_type ('risk'|'proposal'|'expiry'|'suggestion'), subject_id (id from the list endpoints),
// className, compact? (hides affected facilities), onAction? (called for a recommended action; default links:
// proposal -> /redistribution?proposal=id, expiry -> /expiry, procurement/PO -> /procurement, transfer -> /transfers).
// Fetches GET /explanations/{type}/{id}?lang=<current UI language>. Shows headline, driver chips, text, affected
// facilities, recommended actions, a TEMPLATE/LLM method badge and a "facts" toggle with the raw facts JSON.
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, Braces, Sparkles } from 'lucide-react'
import { useExplanation } from '@/api/hooks'
import type { ExplanationOut, SubjectType } from '@/api/types'
import { cn } from '@/lib/utils'
import { FacilityName } from './EntityName'
import { ErrorState } from './ui/states'
import { Skeleton, SkeletonText } from './ui/skeleton'
import { Tooltip } from './ui/tooltip'

type Action = ExplanationOut['recommended_actions'][number]

const driverTone = {
  risk: 'bg-high-soft text-high-fg ring-high/30',
  good: 'bg-low-soft text-low-fg ring-low/30',
  neutral: 'bg-surface-2 text-muted ring-line-strong',
}

/** Default in-app link for a recommended action (null = not navigable). */
export function actionHref(a: Action): string | null {
  const type = (a.type ?? '').toUpperCase()
  const target = a.target_id != null && a.target_id !== '' ? String(a.target_id) : null
  if (type.includes('PROPOSAL') || type.includes('REDISTRIBUT'))
    return target ? `/redistribution?proposal=${encodeURIComponent(target)}` : '/redistribution'
  if (type.includes('TRANSFER')) return '/transfers'
  // Backend action types: FIND_STOCK (target = medicine id), OPEN_FORECAST (target = "facility/medicine").
  if (type.includes('FIND_STOCK') || type.includes('AVAILAB'))
    return target ? `/availability?medicine=${encodeURIComponent(target)}` : '/availability'
  if (type.includes('FORECAST')) return target && /^\d+\/\d+$/.test(target) ? `/medicine/${target}` : null
  if (type.includes('EXPIRY') || type.includes('USE_FIRST') || type.includes('RETURN'))
    return target ? `/expiry?item=${encodeURIComponent(target)}` : '/expiry'
  if (type.includes('PROCUR') || type.includes('PO') || type.includes('ORDER')) return '/procurement'
  return null
}

export function WhyPanel({
  subject_type,
  subject_id,
  className,
  compact,
  onAction,
}: {
  subject_type: SubjectType
  subject_id: string | number | null | undefined
  className?: string
  compact?: boolean
  onAction?: (a: Action) => void
}) {
  const { t } = useTranslation()
  const q = useExplanation(subject_type, subject_id)
  const [showFacts, setShowFacts] = useState(false)
  const factsId = useId()
  const ex = q.data
  // Tolerate partial responses (missing arrays/text) instead of crashing the page.
  const drivers = ex?.drivers ?? []
  const affected = ex?.affected_facilities ?? []
  const actions = ex?.recommended_actions ?? []

  if (q.isLoading) {
    return (
      <div className={cn('space-y-3', className)} aria-busy="true">
        <span className="sr-only">{t('common.loading')}</span>
        <Skeleton className="h-5 w-3/4" />
        <div className="flex gap-2">
          <Skeleton className="h-6 w-24 rounded-full" />
          <Skeleton className="h-6 w-20 rounded-full" />
          <Skeleton className="h-6 w-28 rounded-full" />
        </div>
        <SkeletonText lines={3} />
      </div>
    )
  }
  if (q.isError) return <ErrorState compact error={q.error} onRetry={() => q.refetch()} className={className} />
  if (!ex) return <p className={cn('text-sm text-muted', className)}>{t('why.none')}</p>

  return (
    <div className={cn('space-y-3', className)}>
      <div className="flex items-start justify-between gap-3">
        <p className="text-base leading-6 font-semibold">{ex.headline}</p>
        <Tooltip content={t('why.methodHint')} align="end">
          <span
            tabIndex={0}
            className={cn(
              'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-bold tracking-wider ring-1 ring-inset',
              ex.method === 'LLM' ? 'bg-brand-soft text-brand-ink ring-brand/30' : 'bg-surface-2 text-muted ring-line-strong',
            )}
          >
            {ex.method === 'LLM' && <Sparkles className="size-3" aria-hidden />}
            {ex.method === 'LLM' ? t('why.llm') : t('why.template')}
          </span>
        </Tooltip>
      </div>

      {drivers.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label={t('why.drivers')}>
          {drivers.map((d) => (
            <li
              key={d.key}
              className={cn(
                'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ring-1 ring-inset',
                driverTone[d.tone] ?? driverTone.neutral,
              )}
            >
              <span className="font-semibold tabular-nums">{d.value}</span>
              <span>{d.label}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="space-y-2 text-sm leading-6 text-ink">
        {(ex.text ?? '')
          .split(/\n{2,}/)
          .filter(Boolean)
          .map((p, i) => (
            <p key={i}>{p}</p>
          ))}
      </div>

      {!compact && affected.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-subtle uppercase">{t('why.affected')}</h3>
          <ul className="flex flex-wrap gap-x-3 gap-y-1 text-sm">
            {affected.map((f) => (
              <li key={f.id}>
                <FacilityName facility={f} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {actions.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-subtle uppercase">{t('why.actions')}</h3>
          <ul className="space-y-1">
            {actions.map((a, i) => {
              const href = actionHref(a)
              const cls =
                'inline-flex min-h-9 items-center gap-1.5 rounded-md text-sm font-medium text-brand-ink hover:underline'
              return (
                <li key={`${a.type}-${a.target_id ?? i}`}>
                  {onAction ? (
                    <button type="button" className={cls} onClick={() => onAction(a)}>
                      <ArrowRight className="size-4" aria-hidden />
                      {a.label}
                    </button>
                  ) : href ? (
                    <Link to={href} className={cls}>
                      <ArrowRight className="size-4" aria-hidden />
                      {a.label}
                    </Link>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-sm">
                      <ArrowRight className="size-4 text-subtle" aria-hidden />
                      {a.label}
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      )}

      <div>
        <button
          type="button"
          aria-expanded={showFacts}
          aria-controls={factsId}
          onClick={() => setShowFacts((s) => !s)}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-md text-xs font-semibold text-muted hover:text-ink"
        >
          <Braces className="size-3.5" aria-hidden />
          {showFacts ? t('why.hideFacts') : t('why.showFacts')}
        </button>
        {showFacts && (
          <pre
            id={factsId}
            className="mt-1 max-h-72 overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-[11px] leading-4 text-ink"
          >
            {JSON.stringify(ex.facts, null, 2)}
          </pre>
        )}
      </div>
    </div>
  )
}
