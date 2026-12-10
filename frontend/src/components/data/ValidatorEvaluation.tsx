// "How the validator was checked" (GET /uploads/evaluation, upload:manage or audit:read): error injection per rule,
// false alarms on clean rows, and the consumption-outlier threshold sweep. Runs only when asked (about a second on
// the server). Every number comes from the response; the honest caveat (deterministic rules, recall 1.0 is not a
// statistical result) is shown next to the table.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FlaskConical, Play } from 'lucide-react'
import { useUploadEvaluation } from '@/api/hooks'
import type { UploadEvaluation } from '@/api/types'
import { SectionCard } from '@/components/SectionCard'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { SkeletonText } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { formatDate, formatNumber, formatPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import { DataTrustMethodNotes, num } from './MethodNotes'
import './i18n'

/** "10x_mean" -> 10 (sort key) and "10×" (label). */
function multiplier(key: string): { k: number; label: string } {
  const m = /^(\d+(?:\.\d+)?)x/.exec(key)
  const k = m ? Number(m[1]) : Number.NaN
  return { k, label: m ? `${m[1]}×` : key }
}

function Sweep({ ev }: { ev: UploadEvaluation }) {
  const { t } = useTranslation()
  const out = ev.consumption_outlier
  const keys = Array.from(new Set(out.threshold_sweep.flatMap((r) => Object.keys(r.detection ?? {})))).sort(
    (a, b) => multiplier(a).k - multiplier(b).k,
  )
  const spikes = (out.injected_spikes ?? {}) as Record<string, unknown>
  const ge = (spikes.detection_rate_mean_ge_1 ?? null) as Record<string, number | null> | null
  const lt = (spikes.detection_rate_mean_lt_1 ?? null) as Record<string, number | null> | null
  const series = num(spikes.series)
  const seriesGe = num(spikes.series_mean_ge_1)
  return (
    <div>
      <h3 className="text-sm font-semibold">{t('dataTrust.evaluation.outlier')}</h3>
      <p className="mt-1 font-mono text-xs break-words text-muted">{out.rule}</p>
      <p className="mt-1 text-sm text-ink tabular-nums">
        {t('dataTrust.evaluation.flagRate', {
          flagged: formatNumber(out.real_days_flagged),
          days: formatNumber(out.real_days_scored),
          rate: formatPercent(out.flag_rate_on_real_days, 2),
        })}
      </p>
      <div className="mt-2 overflow-x-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">{t('dataTrust.evaluation.sweep')}</caption>
          <thead className="bg-surface-2 text-xs text-muted">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-semibold">
                {t('dataTrust.evaluation.threshold')}
              </th>
              <th scope="col" className="px-3 py-2 text-right font-semibold">
                {t('dataTrust.evaluation.flagRateCol')}
              </th>
              {keys.map((k) => (
                <th key={k} scope="col" className="px-3 py-2 text-right font-semibold">
                  {t('dataTrust.evaluation.spike', { k: multiplier(k).label })}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {out.threshold_sweep.map((r) => {
              const chosen = r.threshold === out.threshold
              return (
                <tr
                  key={r.threshold}
                  className={cn('border-t border-line tabular-nums', chosen && 'bg-brand-soft/40 font-semibold')}
                >
                  <th scope="row" className="px-3 py-1.5 text-left font-medium">
                    {formatNumber(r.threshold, 1)}
                    {chosen && (
                      <Badge tone="brand" className="ml-2">
                        {t('dataTrust.evaluation.chosen')}
                      </Badge>
                    )}
                  </th>
                  <td className="px-3 py-1.5 text-right">{formatPercent(r.flag_rate_on_real_days, 2)}</td>
                  {keys.map((k) => (
                    <td key={k} className="px-3 py-1.5 text-right">
                      {formatPercent(r.detection?.[k] ?? null)}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {ge && lt && series !== null && seriesGe !== null && (
        <p className="mt-2 text-xs text-muted tabular-nums">
          {t('dataTrust.evaluation.byVolume', {
            ge: seriesGe,
            lt: series - seriesGe,
            geRates: keys
              .filter((k) => k in ge)
              .map((k) => `${multiplier(k).label} ${formatPercent(ge[k])}`)
              .join(', '),
            ltRates: keys
              .filter((k) => k in lt)
              .map((k) => `${multiplier(k).label} ${formatPercent(lt[k])}`)
              .join(', '),
          })}
        </p>
      )}
      {out.note && <p className="mt-1 text-xs text-subtle">{out.note}</p>}
    </div>
  )
}

export function ValidatorEvaluation() {
  const { t, i18n } = useTranslation()
  const [asked, setAsked] = useState(false)
  const q = useUploadEvaluation({ enabled: asked })
  const ev = q.data
  const sc = ev?.stock_count
  return (
    <SectionCard
      title={t('dataTrust.evaluation.title')}
      description={t('dataTrust.evaluation.hint')}
      icon={FlaskConical}
      actions={
        !ev && (
          <Button variant="outline" size="sm" loading={q.isFetching} onClick={() => setAsked(true)}>
            {!q.isFetching && <Play className="size-4" aria-hidden />}
            {q.isFetching ? t('dataTrust.evaluation.running') : t('dataTrust.evaluation.run')}
          </Button>
        )
      }
    >
      {!asked ? (
        <p className="text-sm text-muted">{t('dataTrust.evaluation.idle')}</p>
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : !ev || !sc ? (
        <SkeletonText lines={6} />
      ) : (
        <div className="space-y-5">
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-lg bg-surface-2/70 px-3 py-2">
              <dt className="text-xs text-subtle">{t('dataTrust.evaluation.cleanErrors')}</dt>
              <dd className="text-metric-sm tabular-nums">
                {formatNumber(sc.clean_rows_with_error)} / {formatNumber(sc.clean_rows)}
              </dd>
            </div>
            <div className="rounded-lg bg-surface-2/70 px-3 py-2">
              <dt className="text-xs text-subtle">{t('dataTrust.evaluation.cleanWarnings')}</dt>
              <dd className="text-metric-sm tabular-nums">
                {formatNumber(sc.clean_rows_with_warning)} / {formatNumber(sc.clean_rows)}
              </dd>
            </div>
            <div className="rounded-lg bg-surface-2/70 px-3 py-2">
              <dt className="text-xs text-subtle">{t('dataTrust.evaluation.rules')}</dt>
              <dd className="text-metric-sm tabular-nums">{formatNumber(sc.rules.length)}</dd>
            </div>
            <div className="rounded-lg bg-surface-2/70 px-3 py-2">
              <dt className="text-xs text-subtle">{t('dataTrust.evaluation.macroRecall')}</dt>
              <dd className="text-metric-sm tabular-nums">{formatPercent(sc.macro_recall)}</dd>
            </div>
          </dl>
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full border-collapse text-sm">
              <caption className="sr-only">{t('dataTrust.evaluation.tableCaption')}</caption>
              <thead className="bg-surface-2 text-xs text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t('dataTrust.evaluation.rule')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold">
                    {t('dataTrust.evaluation.severity')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">
                    {t('dataTrust.evaluation.injected')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">
                    {t('dataTrust.evaluation.detected')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">
                    {t('dataTrust.evaluation.other')}
                  </th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">
                    {t('dataTrust.evaluation.recall')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {sc.rules.map((r) => (
                  <tr key={r.code} className="border-t border-line tabular-nums">
                    <th scope="row" className="px-3 py-1.5 text-left font-mono text-xs font-semibold">
                      {r.code}
                    </th>
                    <td className="px-3 py-1.5 text-xs text-muted">{t(`dataTrust.evaluation.sev.${r.severity}`)}</td>
                    <td className="px-3 py-1.5 text-right">{formatNumber(r.injected)}</td>
                    <td className="px-3 py-1.5 text-right">{formatNumber(r.detected)}</td>
                    <td className="px-3 py-1.5 text-right">{formatNumber(r.rows_with_other_codes)}</td>
                    <td className="px-3 py-1.5 text-right font-medium">{formatPercent(r.recall)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Sweep ev={ev} />
          <DataTrustMethodNotes
            items={[
              t('dataTrust.notes.evalDeterministic'),
              t('dataTrust.notes.evalStream', { stream: ev.rng_stream, date: formatDate(ev.sim_date, i18n.language) }),
            ]}
          />
        </div>
      )}
    </SectionCard>
  )
}
