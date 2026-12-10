// ConstraintChecklist: tick/cross list of safety checks (donor safety stock, shelf life, cold chain, ...).
// Props: checks: {key?, label, passed, detail?}[] (API Check[] fits), loading?, title? (default "Constraint checks";
// it is also the region name), showSummary? (default true), className, plus:
//   verdict?: a banner first: "All N checks passed" (low tone, ShieldCheck) or "F of N checks failed" (critical,
//             ShieldX); aria-live polite; it replaces the small summary line.
//   checking?: the banner turns neutral with a spinner while the engine re-checks (no colour flash).
//   cascadeKey?: rows cascade in (check-in 45 ms stagger, icons pop) whenever this key changes; the same key never
//             replays, so live quantity re-checks keep the list still.
// Passed rows are quiet (divided list); a failed row is the only filled row.
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleX, ShieldCheck, ShieldX } from 'lucide-react'
import { cn } from '@/lib/utils'
import { SkeletonText } from './ui/skeleton'
import { Spinner } from './ui/spinner'

export type ChecklistItem = { key?: string; label: string; passed: boolean; detail?: string | null }

function Verdict({
  total,
  failed,
  checking,
  delayMs,
}: {
  total: number
  failed: number
  checking?: boolean
  delayMs: number
}) {
  const { t } = useTranslation()
  const state = checking ? 'checking' : failed ? 'fail' : 'pass'
  // Only the first state for this cascade waits for the rows; later pass/fail changes fade in at once.
  const [initial] = useState(state)
  const changed = useRef(false)
  if (state !== initial) changed.current = true
  return (
    <div aria-live="polite">
      <div
        key={state}
        className={cn(
          'flex animate-fade-in items-center gap-3 rounded-lg px-3 py-2.5 ring-1 ring-inset',
          state === 'pass' && 'bg-low-soft ring-low/30',
          state === 'fail' && 'bg-critical-soft ring-critical/30',
          state === 'checking' && 'bg-surface-2 ring-line',
        )}
        style={{ animationDelay: `${changed.current ? 0 : delayMs}ms` }}
      >
        {state === 'checking' ? (
          <Spinner size={16} label={t('checks.checking')} className="shrink-0" />
        ) : state === 'pass' ? (
          <ShieldCheck className="size-6 shrink-0 text-low-fg" aria-hidden />
        ) : (
          <ShieldX className="size-6 shrink-0 text-critical-fg" aria-hidden />
        )}
        <div className="min-w-0">
          {state === 'checking' ? (
            <p className="text-sm text-muted">{t('checks.checking')}</p>
          ) : state === 'pass' ? (
            <>
              <p className="text-sm font-semibold text-low-fg">{t('checks.verdictPass', { total })}</p>
              <p className="text-xs text-muted">{t('checks.verdictSub')}</p>
            </>
          ) : (
            <>
              <p className="text-sm font-semibold text-critical-fg">{t('checks.verdictFail', { failed, total })}</p>
              <p className="text-xs text-muted">{t('checks.verdictFailSub')}</p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function ConstraintChecklist({
  checks,
  loading,
  title,
  showSummary = true,
  className,
  verdict,
  checking,
  cascadeKey,
}: {
  checks: ChecklistItem[] | undefined
  loading?: boolean
  title?: string
  showSummary?: boolean
  className?: string
  verdict?: boolean
  checking?: boolean
  cascadeKey?: string
}) {
  const { t } = useTranslation()
  const list = checks ?? []
  const failed = list.filter((c) => !c.passed).length
  const summary = showSummary && !verdict
  const cascade = cascadeKey !== undefined
  return (
    <div role="group" className={cn('space-y-2', className)} aria-label={title || t('checks.title')}>
      {(title !== '' || summary) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {title !== '' && <h3 className="text-sm font-semibold">{title ?? t('checks.title')}</h3>}
          {summary && checks && !loading && (
            <span
              className={cn('text-xs font-semibold', failed ? 'text-critical-fg' : 'text-low-fg')}
              aria-live="polite"
            >
              {failed ? t('checks.failed', { count: failed }) : t('checks.allPassed')}
            </span>
          )}
        </div>
      )}
      {verdict && checks && (
        <Verdict
          key={`verdict-${cascadeKey ?? ''}`}
          total={list.length}
          failed={failed}
          checking={checking}
          delayMs={cascade ? list.length * 45 + 120 : 0}
        />
      )}
      {loading && !checks ? (
        <SkeletonText lines={4} />
      ) : (
        <ul key={`rows-${cascadeKey ?? ''}`} className="divide-y divide-line">
          {list.map((c, i) => (
            <li
              key={c.key ?? i}
              className={cn(
                'flex items-start gap-2.5 text-sm',
                c.passed ? 'px-1 py-2.5' : 'my-1 rounded-lg border-y-0 bg-critical-soft px-2.5 py-2.5',
                cascade && 'animate-check-in',
              )}
              style={cascade ? { animationDelay: `${i * 45}ms` } : undefined}
            >
              {c.passed ? (
                <CircleCheck
                  className={cn('mt-0.5 size-4.5 shrink-0 text-low', cascade && 'animate-pop')}
                  style={cascade ? { animationDelay: `${i * 45 + 80}ms` } : undefined}
                  aria-hidden
                />
              ) : (
                <CircleX
                  className={cn('mt-0.5 size-4.5 shrink-0 text-critical', cascade && 'animate-pop')}
                  style={cascade ? { animationDelay: `${i * 45 + 80}ms` } : undefined}
                  aria-hidden
                />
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
    </div>
  )
}
