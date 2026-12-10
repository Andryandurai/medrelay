// DetectorComparison (Models page): GET /signals/eval as a method comparison table (precision,
// recall, F1, median detection delay, false alarms per 30 days, signals) for scan, CUSUM, EWMA and the cluster
// rule, the selected method marked (icon + text), the stored union row, and a per-outbreak timeline (delay in
// days or 'missed') for every method. Caption: simulated ground truth, in-sample, 1 seed. Neutral colours only.
// Props: data (SignalsEvalOut).
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleDashed } from 'lucide-react'
import type { DetectorScore, SignalsEvalOut } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { formatDate, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

/** Comparison metrics with a fixed 2 decimals (0.80, 1.00) so columns read evenly. */
const f2 = (v: number | null | undefined) => (typeof v === 'number' && Number.isFinite(v) ? v.toFixed(2) : '—')

const ORDER = ['scan', 'cusum', 'ewma', 'rule']

function methodName(t: (k: string, o?: Record<string, unknown>) => string, m: string) {
  return t(`models.det.names.${m}`, { defaultValue: m.toUpperCase() })
}

function Row({ s, selected, label }: { s: DetectorScore; selected: boolean; label: string }) {
  const { t } = useTranslation()
  return (
    <tr className={cn('border-t border-line', selected && 'bg-brand-soft/40')}>
      <th
        scope="row"
        className={cn('px-3 py-2 text-left font-medium', selected && 'shadow-[inset_3px_0_0_var(--mr-brand)]')}
      >
        <span className="inline-flex flex-wrap items-center gap-1.5">
          {label}
          {selected && (
            <Badge tone="brand" className="font-semibold">
              <CircleCheck className="size-3.5" aria-hidden />
              {t('models.det.selected')}
            </Badge>
          )}
        </span>
      </th>
      <td className="px-3 py-2 text-right tabular-nums">{f2(s.precision)}</td>
      <td className="px-3 py-2 text-right tabular-nums">{f2(s.recall)}</td>
      <td className="px-3 py-2 text-right font-semibold tabular-nums">{f2(s.f1)}</td>
      <td className="px-3 py-2 text-right tabular-nums">
        {s.detection_lag_days === null ? '—' : t('models.det.lagDays', { n: formatNumber(s.detection_lag_days, 1) })}
      </td>
      <td className="px-3 py-2 text-right tabular-nums">{f2(s.false_alarms_per_30d)}</td>
      <td className="px-3 py-2 text-right tabular-nums">{formatNumber(s.n_signals)}</td>
    </tr>
  )
}

export function DetectorComparison({ data }: { data: SignalsEvalOut }) {
  const { t, i18n } = useTranslation()
  const methods = [...data.methods].sort((a, b) => ORDER.indexOf(a.method) - ORDER.indexOf(b.method))
  const eventsByMethod = data.events ?? {}
  const firstEvents = eventsByMethod[methods[0]?.method] ?? Object.values(eventsByMethod)[0] ?? []
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted">
        {data.eval_start && data.eval_end
          ? t('models.det.hint', {
              start: formatDate(data.eval_start, i18n.language),
              end: formatDate(data.eval_end, i18n.language),
            })
          : null}{' '}
        <span className="font-medium text-ink">{t('models.det.caption', { n: data.n_events })}</span>
      </p>
      {/* A wide table (Tamil) scrolls sideways: the scroll box is a keyboard-scroll target (WCAG 2.1.1). */}
      <div
        className="relative overflow-x-auto rounded-lg border border-line"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- keyboard-scroll target
        tabIndex={0}
        role="region"
        aria-label={t('models.det.title')}
      >
        <table className="w-full text-sm">
          <caption className="sr-only">{t('models.det.title')}</caption>
          <thead className="bg-surface-2/70 text-xs text-muted">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-semibold">
                {t('models.det.method')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.precision')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.recall')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.f1')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.lag')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.fa')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('models.det.signals')}
              </th>
            </tr>
          </thead>
          <tbody>
            {methods.map((s) => (
              <Row key={s.method} s={s} selected={s.method === data.selected} label={methodName(t, s.method)} />
            ))}
            {data.stored && (
              <tr className="border-t-2 border-line-strong bg-surface-2/40">
                <th scope="row" className="px-3 py-2 text-left font-medium">
                  {t('models.det.stored', { methods: data.stored.methods.map((m) => methodName(t, m)).join(' + ') })}
                  <span className="block text-xs font-normal text-subtle">{t('models.det.storedHint')}</span>
                </th>
                <td className="px-3 py-2 text-right tabular-nums">{f2(data.stored.precision)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{f2(data.stored.recall)}</td>
                <td className="px-3 py-2 text-right font-semibold tabular-nums">{f2(data.stored.f1)}</td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {data.stored.detection_lag_days === null
                    ? '—'
                    : t('models.det.lagDays', { n: formatNumber(data.stored.detection_lag_days, 1) })}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{f2(data.stored.false_alarms_per_30d)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(data.stored.n_signals)}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {firstEvents.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold">{t('models.det.timeline')}</h3>
          <p className="mb-2 text-xs text-muted">{t('models.det.timelineHint')}</p>
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- keyboard-scroll target */}
          <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label={t('models.det.timeline')}>
            <table className="w-full text-sm">
              <caption className="sr-only">{t('models.det.timeline')}</caption>
              <thead className="text-xs text-muted">
                <tr>
                  <th scope="col" className="py-1.5 pr-3 text-left font-semibold">
                    {t('models.det.method')}
                  </th>
                  {firstEvents.map((e) => (
                    <th
                      key={e.event_id}
                      scope="col"
                      className="px-1.5 py-1.5 text-center font-semibold whitespace-nowrap"
                    >
                      {t('models.det.event', { id: e.event_id, group: e.group })}
                      <span className="block font-normal text-subtle">{formatDate(e.start, i18n.language)}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {methods.map((s) => {
                  const evs = eventsByMethod[s.method] ?? []
                  return (
                    <tr key={s.method} className="border-t border-line">
                      <th scope="row" className="py-1.5 pr-3 text-left font-medium whitespace-nowrap">
                        {methodName(t, s.method)}
                      </th>
                      {firstEvents.map((fe) => {
                        const e = evs.find((x) => x.event_id === fe.event_id)
                        const hit = !!e?.detected
                        return (
                          <td key={fe.event_id} className="px-1.5 py-1.5 text-center">
                            <span
                              className={cn(
                                'inline-flex min-w-16 items-center justify-center gap-1 rounded-md border px-2 py-1 text-xs tabular-nums',
                                hit
                                  ? 'border-brand/40 bg-brand-soft/50 font-semibold text-brand-ink'
                                  : 'border-dashed border-line-strong text-muted',
                              )}
                            >
                              {hit ? (
                                <CircleCheck className="size-3.5" aria-hidden />
                              ) : (
                                <CircleDashed className="size-3.5" aria-hidden />
                              )}
                              {hit
                                ? t('models.det.lagDays', { n: formatNumber(e?.lag_days ?? 0) })
                                : t('models.det.missed')}
                            </span>
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-subtle">{t('models.det.caption', { n: data.n_events })}</p>
        </div>
      )}
    </div>
  )
}
