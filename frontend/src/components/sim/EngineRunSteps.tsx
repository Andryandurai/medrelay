// EngineRunSteps: one engine run's pipeline steps as horizontal timing bars (ms), with ok/error/skipped icon + text.
// Also exports RunStatusBadge (OK / PARTIAL / FAILED / RUNNING) and RunMeta (trigger, sim date, duration, version).
// Props (EngineRunSteps): run (EngineRun), className. Used by the Scenario Lab and the Models page.
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleSlash, CircleX, Loader, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { EngineRun, EngineStep } from '@/api/types'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { formatDate, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

const runMeta: Record<EngineRun['status'], { tone: BadgeTone; icon: LucideIcon }> = {
  OK: { tone: 'low', icon: CircleCheck },
  PARTIAL: { tone: 'medium', icon: TriangleAlert },
  FAILED: { tone: 'critical', icon: CircleX },
  RUNNING: { tone: 'brand', icon: Loader },
}

export function RunStatusBadge({ status }: { status: EngineRun['status'] | string }) {
  const m = runMeta[status as EngineRun['status']] ?? { tone: 'neutral' as BadgeTone, icon: CircleSlash }
  const Icon = m.icon
  return (
    <Badge tone={m.tone} className="font-semibold">
      <Icon className="size-3.5" aria-hidden />
      {status}
    </Badge>
  )
}

/** "1,234 ms" below 10 s, else "12.3 s". */
export function formatRunDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—'
  return ms < 10_000 ? `${formatNumber(Math.round(ms))} ms` : `${formatNumber(ms / 1000, 1)} s`
}

const stepIcon: Record<EngineStep['status'], { icon: LucideIcon; cls: string }> = {
  ok: { icon: CircleCheck, cls: 'text-low-fg' },
  error: { icon: CircleX, cls: 'text-critical-fg' },
  skipped: { icon: CircleSlash, cls: 'text-subtle' },
}

export function RunMeta({ run, className }: { run: EngineRun; className?: string }) {
  const { t, i18n } = useTranslation()
  return (
    <dl className={cn('grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4', className)}>
      <div>
        <dt className="text-xs text-subtle">{t('run.status')}</dt>
        <dd className="mt-0.5">
          <RunStatusBadge status={run.status} />
        </dd>
      </div>
      <div>
        <dt className="text-xs text-subtle">{t('run.trigger')}</dt>
        <dd className="mt-0.5 font-medium">{run.trigger}</dd>
      </div>
      <div>
        <dt className="text-xs text-subtle">{t('run.simDate')}</dt>
        <dd className="mt-0.5 font-medium tabular-nums">{formatDate(run.sim_date, i18n.language)}</dd>
      </div>
      <div>
        <dt className="text-xs text-subtle">{t('run.duration')}</dt>
        <dd className="mt-0.5 font-medium tabular-nums">{formatRunDuration(run.duration_ms)}</dd>
      </div>
    </dl>
  )
}

export function EngineRunSteps({ run, className }: { run: EngineRun; className?: string }) {
  const { t } = useTranslation()
  const steps = run.steps ?? []
  const max = Math.max(1, ...steps.map((s) => s.ms || 0))
  const summary = steps.map((s) => `${s.name} ${formatRunDuration(s.ms)} ${t(`run.${s.status}`)}`).join(', ')
  return (
    <div className={className}>
      <p className="sr-only">{t('run.stepsAria', { summary })}</p>
      <ol className="space-y-1.5" aria-hidden>
        {steps.map((s) => {
          const si = stepIcon[s.status] ?? stepIcon.skipped
          const Icon = si.icon
          return (
            <li key={s.name} className="grid grid-cols-[minmax(7rem,10rem)_1fr_auto] items-center gap-2 text-sm">
              <span className="flex min-w-0 items-center gap-1.5">
                <Icon className={cn('size-4 shrink-0', si.cls)} aria-hidden />
                <span className="truncate font-medium" title={s.name}>
                  {s.name}
                </span>
              </span>
              <span className="relative h-2.5 rounded-full bg-surface-2" aria-hidden>
                <span
                  className={cn(
                    'absolute inset-y-0 left-0 rounded-full',
                    s.status === 'error' ? 'bg-critical' : s.status === 'skipped' ? 'bg-line-strong' : 'bg-brand',
                  )}
                  style={{ width: `${Math.max(2, ((s.ms || 0) / max) * 100)}%` }}
                />
              </span>
              <span className="w-20 text-right text-xs tabular-nums text-muted">
                {s.status === 'ok' ? formatRunDuration(s.ms) : t(`run.${s.status}`)}
              </span>
              {s.error && (
                <span className="col-span-3 pl-6 text-xs break-words text-critical-fg" role="note">
                  {s.error}
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
