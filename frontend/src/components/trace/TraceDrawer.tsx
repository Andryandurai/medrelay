// TraceDrawer: "How this was computed" for one number (GET /trace/{subject_type}/{subject_id}, fetched only while
// open). Sections: subject values; engine run (id, sim date, time, trigger, version, duration, latest?) with step
// timings; inputs (parameters at run time with a "changed since run" badge, then per series: model + demand class +
// backtest, data window with a 14-day bar strip, batches at run vs now, incoming shipments, stock check, RNG
// stream; another facility's series is a muted "redacted" card for facility-scoped roles); lineage (pipeline steps
// with ms, what each produced and its table); method (formulas, monospace) and explanation method; proposals add
// alternatives considered (redacted rows hidden) and constraint checks.
// Props: open, onClose, type (TraceSubjectType), id (string | number; forecast = "facility_id:medicine_id"),
// title? (what is traced, e.g. "Facility A × Medicine X"; shown under the drawer title).
// No motion beyond the Drawer's own slide (reduced-motion safe via index.css). Risk colours are not used for the
// "changed since run" / "stock moved" cautions (neutral + icon); pass/fail checks use low/critical like
// ConstraintChecklist.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, CircleSlash, X } from 'lucide-react'
import { useTrace } from '@/api/hooks'
import type { TraceOut, TraceSeries, TraceSubjectType } from '@/api/types'
import { formatDate, formatDateTime, formatNumber, formatPercent } from '@/lib/format'
import { utcTs } from '../data/time'
import { cn } from '@/lib/utils'
import { Badge } from '../ui/badge'
import { Drawer } from '../ui/dialog'
import { Skeleton } from '../ui/skeleton'
import { ErrorState } from '../ui/states'

export type TraceDrawerProps = {
  open: boolean
  onClose: () => void
  type: TraceSubjectType
  id: string | number
  title?: ReactNode
}

const PCT_KEYS = /^(p_stockout_|share_|coverage|p90_coverage)/

/** Humanises an API key: "p_stockout_7d" -> "p stockout 7d". */
function humanKey(k: string): string {
  return k.replace(/_/g, ' ')
}

function fmtValue(key: string, v: unknown): string {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'boolean') return v ? '✓' : '✗'
  if (typeof v === 'number') {
    if (PCT_KEYS.test(key) && v >= 0 && v <= 1) return formatPercent(v, 1)
    return Number.isInteger(v) ? formatNumber(v) : formatNumber(v, Math.abs(v) < 10 ? 3 : 1)
  }
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>
    if ('p10' in o || 'p50' in o || 'p90' in o)
      return ['p10', 'p50', 'p90'].map((q) => `${q.toUpperCase()} ${fmtValue('', o[q])}`).join(' · ')
    if ('passed' in o && 'total' in o) return `${o.passed} / ${o.total}`
    return JSON.stringify(v)
  }
  return String(v)
}

function Section({ title, children, className }: { title: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('border-b border-line px-4 py-4 last:border-b-0', className)}>
      <h3 className="mb-2 text-xs font-semibold tracking-wider text-subtle uppercase">{title}</h3>
      {children}
    </section>
  )
}

function KeyValues({ rows }: { rows: [ReactNode, ReactNode, ReactNode?][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v, extra], i) => (
        <div key={i} className="contents">
          <dt className="min-w-0 text-muted">{k}</dt>
          <dd className="text-right font-medium tabular-nums">
            {v}
            {extra}
          </dd>
        </div>
      ))}
    </dl>
  )
}

/** Proportional bars for step timings (plain divs, no animation). */
function StepBars({ steps }: { steps: { name: string; status: string; ms: number | null }[] }) {
  const { t } = useTranslation()
  const max = Math.max(1, ...steps.map((s) => s.ms ?? 0))
  return (
    <ul className="space-y-1">
      {steps.map((s) => (
        <li key={s.name} className="grid grid-cols-[6.5rem_minmax(0,1fr)_4.5rem] items-center gap-2 text-xs">
          <span className={cn('truncate font-medium', s.status !== 'ok' && 'text-subtle')}>{s.name}</span>
          <span className="h-2 rounded-full bg-surface-2" aria-hidden>
            <span
              className="block h-2 rounded-full bg-brand/70"
              style={{ width: `${Math.max(2, ((s.ms ?? 0) / max) * 100)}%` }}
            />
          </span>
          <span className="text-right text-muted tabular-nums">
            {s.ms == null ? s.status : t('trace.ms', { ms: formatNumber(s.ms, s.ms < 10 ? 1 : 0) })}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** 14-day issued strip: bars scaled to the window max; the numbers are in the accessible label. */
function IssuedStrip({ days }: { days: { date: string; issued: number; unmet: number }[] }) {
  const { t, i18n } = useTranslation()
  if (!days.length) return null
  const max = Math.max(1, ...days.map((d) => d.issued + d.unmet))
  const label = `${t('trace.last14')}: ${days.map((d) => `${formatDate(d.date, i18n.language)} ${d.issued}`).join(', ')}`
  return (
    <div className="mt-2">
      <p className="mb-1 text-xs text-muted">{t('trace.last14')}</p>
      <div role="img" aria-label={label} className="flex h-10 items-end gap-0.5">
        {days.map((d) => (
          <span key={d.date} className="flex flex-1 flex-col justify-end" title={`${d.date}: ${d.issued}`}>
            <span
              className="block rounded-sm bg-brand/60"
              style={{ height: `${Math.max(2, (d.issued / max) * 40)}px` }}
            />
          </span>
        ))}
      </div>
    </div>
  )
}

function SeriesCard({ s }: { s: TraceSeries }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const head = (
    <p className="mb-2 flex flex-wrap items-center gap-2 text-sm font-semibold">
      <Badge tone="outline">{t(`trace.role.${s.role}`)}</Badge>
      <span className="min-w-0">{s.facility?.name ?? '—'}</span>
    </p>
  )
  if (s.redacted)
    return (
      <div className="rounded-lg border border-dashed border-line-strong bg-surface-2 p-3">
        {head}
        <p className="flex items-center gap-2 text-sm text-muted">
          <CircleSlash className="size-4 shrink-0" aria-hidden />
          {t('trace.redacted')}
        </p>
      </div>
    )
  const f = s.forecast
  const sc = s.stock_check
  return (
    <div className="rounded-lg border border-line p-3">
      {head}
      {f && (
        <KeyValues
          rows={[
            [t('trace.model'), f.model],
            [t('trace.demandClass'), `${f.demand_class} (ADI ${fmtValue('', f.adi)}, CV² ${fmtValue('', f.cv2)})`],
            [t('trace.meanDaily'), fmtValue('', f.mean_daily)],
            [t('trace.trend'), f.trend_pct == null ? '—' : `${formatNumber(f.trend_pct, 1)}%`],
            [t('trace.mase'), fmtValue('', f.backtest.mase)],
            [t('trace.wape'), fmtValue('', f.backtest.wape)],
            [t('trace.p90'), fmtValue('p90_coverage', f.backtest.p90_coverage)],
            [
              t('trace.backtest'),
              f.backtest.beats_naive == null
                ? '—'
                : f.backtest.beats_naive
                  ? t('trace.beatsNaive')
                  : t('trace.notBeatsNaive'),
            ],
            ...(f.evaluation?.fva_pct != null
              ? ([[t('trace.fva'), `${formatNumber(f.evaluation.fva_pct, 1)}%`]] as [ReactNode, ReactNode][])
              : []),
          ]}
        />
      )}
      {f?.classification_rule && (
        <p className="mt-2 font-mono text-[11px] leading-5 text-muted">{f.classification_rule}</p>
      )}
      <div className="mt-3">
        <p className="text-xs font-semibold text-muted">{t('trace.history')}</p>
        <p className="text-sm tabular-nums">
          {t('trace.historyLine', {
            from: formatDate(s.history.window.from, lang),
            to: formatDate(s.history.window.to, lang),
            observed: s.history.observed_days,
            zero: s.history.zero_days,
            stockouts: s.history.stockout_days,
          })}
        </p>
        <IssuedStrip days={s.history.last_14_days} />
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {(['at_run', 'current'] as const).map((k) => (
          <div key={k} className="min-w-0">
            <p className="mb-1 text-xs font-semibold text-muted">
              {k === 'at_run' ? t('trace.batchesAtRun') : t('trace.batchesNow')}
            </p>
            {s.batches[k].length === 0 ? (
              <p className="text-xs text-subtle">{t('trace.noBatches')}</p>
            ) : (
              <ul className="space-y-0.5 text-xs tabular-nums">
                {s.batches[k].slice(0, 6).map((b) => (
                  <li key={b.batch_id} className="flex justify-between gap-2">
                    <span className="truncate">{'lot_no' in b ? b.lot_no : `#${b.batch_id}`}</span>
                    <span className="text-muted">{formatDate(b.expiry_date, lang)}</span>
                    <span className="font-medium">{formatNumber(b.qty_on_hand)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
      <div className="mt-3">
        <p className="mb-1 text-xs font-semibold text-muted">{t('trace.incoming')}</p>
        {s.incoming_shipments.length === 0 ? (
          <p className="text-xs text-subtle">{t('trace.noIncoming')}</p>
        ) : (
          <ul className="space-y-0.5 text-xs tabular-nums">
            {s.incoming_shipments.map((x) => (
              <li key={x.id} className="flex justify-between gap-2">
                <span>{formatDate(x.expected_date, lang)}</span>
                <span className="text-muted">{x.source}</span>
                <span className="font-medium">{formatNumber(x.qty)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {sc.changed_since_run != null && (
        <p
          className={cn(
            'mt-3 flex items-start gap-2 rounded-lg px-2.5 py-2 text-xs',
            sc.changed_since_run
              ? 'border border-line-strong bg-surface-2 font-medium text-ink'
              : 'bg-surface-2 text-muted',
          )}
        >
          {sc.changed_since_run ? (
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          ) : (
            <Check className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          )}
          {sc.changed_since_run
            ? t('trace.stockMoved', { run: formatNumber(sc.on_hand_at_run), now: formatNumber(sc.usable_on_hand_now) })
            : t('trace.stockSame')}
        </p>
      )}
      {s.rng_stream && (
        <p className="mt-2 text-xs text-muted">
          {t('trace.rng')}: <code className="font-mono text-[11px] break-all">{s.rng_stream}</code>
        </p>
      )}
    </div>
  )
}

function TraceBody({ data }: { data: TraceOut }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const run = data.run
  const changed = new Set(data.inputs.params_changed_since_run)
  const em = data.explanation_method
  return (
    <>
      <p className="border-b border-line bg-surface-2 px-4 py-2 text-xs font-medium text-muted">
        {t('trace.simulated')}
      </p>
      <Section title={t('trace.values')}>
        <KeyValues rows={Object.entries(data.subject.values).map(([k, v]) => [humanKey(k), fmtValue(k, v)])} />
      </Section>
      <Section title={t('trace.run')}>
        {run ? (
          <>
            <KeyValues
              rows={[
                [
                  t('trace.runId'),
                  <code key="id" className="font-mono text-xs">
                    {run.id}
                  </code>,
                ],
                [t('trace.simDate'), formatDate(run.sim_date, lang)],
                [t('trace.ranAt'), formatDateTime(utcTs(run.started_at), lang)],
                [t('trace.trigger'), run.trigger],
                [t('trace.version'), run.engine_version],
                [
                  t('trace.duration'),
                  run.duration_ms == null ? '—' : t('trace.ms', { ms: formatNumber(run.duration_ms) }),
                ],
              ]}
            />
            <p className="mt-2">
              <Badge tone={run.is_latest ? 'brand' : 'outline'}>
                {run.is_latest ? t('trace.latest') : t('trace.older')}
              </Badge>
            </p>
            {run.steps.length > 0 && (
              <div className="mt-3">
                <p className="mb-1 text-xs font-semibold text-muted">{t('trace.steps')}</p>
                <StepBars steps={run.steps} />
              </div>
            )}
          </>
        ) : (
          <p className="text-sm text-muted">{t('trace.noRun')}</p>
        )}
      </Section>
      <Section title={t('trace.inputs')}>
        <p className="mb-1 text-xs font-semibold text-muted">{t('trace.params')}</p>
        <KeyValues
          rows={Object.entries(data.inputs.params).map(([k, v]) => [
            <code key="k" className="font-mono text-xs">
              {k}
            </code>,
            fmtValue(k, v),
            changed.has(k) ? (
              <Badge key="c" tone="outline" className="ml-2">
                {t('trace.changedSinceRun')}
              </Badge>
            ) : undefined,
          ])}
        />
        <p className="mt-1 text-xs text-subtle">{t('trace.paramsSource', { source: data.inputs.params_source })}</p>
        <div className="mt-3 space-y-3">
          {data.inputs.series.map((s, i) => (
            <SeriesCard key={i} s={s} />
          ))}
        </div>
      </Section>
      <Section title={t('trace.lineage')}>
        <ol className="space-y-2">
          {data.lineage.map((l, i) => (
            <li key={l.step} className="flex gap-3 text-sm">
              <span
                className={cn(
                  'mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold',
                  l.status === 'ok' ? 'bg-brand-soft text-brand-ink' : 'bg-surface-2 text-muted',
                )}
                aria-hidden
              >
                {i + 1}
              </span>
              <span className="min-w-0 flex-1">
                <span className="font-medium">{l.step}</span>
                <span className="text-muted">
                  {' '}
                  · {l.status}
                  {l.ms != null ? ` · ${t('trace.ms', { ms: formatNumber(l.ms, l.ms < 10 ? 1 : 0) })}` : ''}
                </span>
                <span className="block text-xs text-muted">
                  {l.produced}
                  {l.table ? (
                    <>
                      {' '}
                      → <code className="font-mono">{l.table}</code>
                    </>
                  ) : null}
                </span>
              </span>
            </li>
          ))}
        </ol>
      </Section>
      <Section title={t('trace.method')}>
        <ul className="space-y-1.5">
          {data.method.formulas.map((f) => (
            <li key={f} className="rounded-md bg-surface-2 px-2.5 py-1.5 font-mono text-[11px] leading-5 break-words">
              {f}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs font-semibold text-muted">{t('trace.explanation')}</p>
        <p className="text-sm">{em.method ? t(`trace.explanationMethod.${em.method}`) : '—'}</p>
        <p className="text-xs text-muted">{em.llm_enabled ? t('trace.llmOn') : t('trace.llmOff')}</p>
        {em.rule && <p className="mt-1 text-xs text-subtle">{em.rule}</p>}
      </Section>
      {data.alternatives_considered && data.alternatives_considered.length > 0 && (
        <Section title={t('trace.alternatives')}>
          <ul className="space-y-2">
            {data.alternatives_considered.map((a, i) => (
              <li
                key={i}
                className={cn('rounded-lg border border-line p-2.5 text-sm', a.redacted && 'bg-surface-2 text-muted')}
              >
                <span className="flex flex-wrap items-center gap-2">
                  <Badge tone="outline">{a.reason_key}</Badge>
                  {a.distance_km != null && (
                    <span className="text-xs text-muted tabular-nums">{formatNumber(a.distance_km, 1)} km</span>
                  )}
                  {a.available_units != null && (
                    <span className="text-xs text-muted tabular-nums">{formatNumber(a.available_units)} u</span>
                  )}
                </span>
                <span className="mt-1 block text-xs">{a.redacted ? t('trace.redactedRow') : a.reason}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {data.constraint_checks && data.constraint_checks.length > 0 && (
        <Section title={t('trace.checks')}>
          <p className="mb-2 text-xs text-muted">
            {t('trace.checksPassed', {
              passed: data.constraint_checks.filter((c) => c.passed).length,
              total: data.constraint_checks.length,
            })}
          </p>
          <ul className="space-y-1 text-sm">
            {data.constraint_checks.map((c) => (
              <li key={c.key} className="flex items-start gap-2">
                {c.passed ? (
                  <Check className="mt-0.5 size-4 shrink-0 text-low" aria-hidden />
                ) : (
                  <X className="mt-0.5 size-4 shrink-0 text-critical" aria-hidden />
                )}
                <span className="sr-only">{c.passed ? '✓' : '✗'}</span>
                <span className="min-w-0">
                  <span className="font-medium">{c.label}</span>
                  {c.detail && <span className="block text-xs text-muted">{c.detail}</span>}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </>
  )
}

export function TraceDrawer({ open, onClose, type, id, title }: TraceDrawerProps) {
  const { t } = useTranslation()
  const q = useTrace(type, id, { enabled: open })
  return (
    <Drawer
      open={open}
      onClose={onClose}
      side="right"
      width="34rem"
      title={`${t('trace.title')} · ${t(`trace.subject.${type}`)}`}
      focusableBody
    >
      {title && <p className="border-b border-line px-4 py-2 text-sm font-medium">{title}</p>}
      {q.isLoading ? (
        <div className="space-y-3 p-4" aria-busy="true" aria-label={t('common.loading')}>
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} compact />
      ) : q.data ? (
        <TraceBody data={q.data} />
      ) : null}
    </Drawer>
  )
}
