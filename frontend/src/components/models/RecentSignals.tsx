// RecentSignals (Models page): the latest run's OUTBREAK rows (GET /signals?kind=OUTBREAK) with a
// method badge and the details of each shape (SCAN: cluster facilities, window, observed vs expected, relative risk,
// LLR, p-value with replications, co-elevated groups; EWMA/CUSUM: statistic vs threshold, alarm days, last alarm;
// RULE: cluster facilities and window), then the latest SPIKE rows (max z, days, detectors). Wording is
// non-clinical ("demand rising together"). Kind badges keep the text 'OUTBREAK' (E2E). Neutral colours only.
// Props: outbreakLimit? (default 8), spikeLimit? (default 5).
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Activity, Megaphone } from 'lucide-react'
import { useSignals } from '@/api/hooks'
import type { SignalRow } from '@/api/types'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { Badge } from '@/components/ui/badge'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatNumber } from '@/lib/format'
import { isNum } from './svg'

/** A p-value with up to 4 decimals (scientific below 0.001). */
function pValue4dp(p: number) {
  return p < 0.001 ? p.toExponential(1) : formatNumber(p, 4)
}

function Detail({ children }: { children: ReactNode }) {
  return <li className="rounded-md bg-surface-2 px-2 py-0.5 tabular-nums">{children}</li>
}

function OutbreakRow({ s }: { s: SignalRow }) {
  const { t, i18n } = useTranslation()
  const d = s.details ?? {}
  const method = String(s.method ?? d.method ?? '').toUpperCase()
  const facilities = s.facilities?.length ? s.facilities : s.facility ? [s.facility] : []
  const n = d.n_facilities ?? facilities.length
  return (
    <li className="space-y-2 rounded-lg border border-line p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge tone="neutral" className="font-semibold">
          <Megaphone className="size-3.5" aria-hidden />
          OUTBREAK
        </Badge>
        {method && <Badge tone="outline">{method}</Badge>}
        <span className="font-medium">{s.therapeutic_group}</span>
        <span className="text-muted tabular-nums">{formatDate(s.date, i18n.language)}</span>
      </div>
      {facilities.length > 0 && (
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-muted">
          <span>
            {isNum(d.radius_km) && d.radius_km > 0
              ? t('models.sig.clusterKm', { count: n, km: formatNumber(d.radius_km, 1) })
              : t('models.sig.cluster', { count: n })}
            :
          </span>
          {facilities.map((f, i) => (
            <span key={f.id} className="inline-flex items-center">
              <FacilityName facility={f} />
              {i < facilities.length - 1 && <span className="text-subtle">,</span>}
            </span>
          ))}
        </p>
      )}
      <ul className="flex flex-wrap gap-1.5 text-xs text-muted">
        {d.window_start && d.window_end && (
          <Detail>
            {t('models.sig.window', {
              from: formatDate(d.window_start, i18n.language),
              to: formatDate(d.window_end, i18n.language),
            })}
          </Detail>
        )}
        {isNum(d.observed) && isNum(d.expected) && (
          <Detail>
            {t('models.sig.obsExp', { obs: formatNumber(d.observed, 0), exp: formatNumber(d.expected, 1) })}
            {isNum(d.relative_risk) && ` · ${t('models.sig.rr', { rr: formatNumber(d.relative_risk, 2) })}`}
          </Detail>
        )}
        {isNum(d.llr) && <Detail>{t('models.sig.llr', { v: formatNumber(d.llr, 2) })}</Detail>}
        {isNum(d.p_value) && (
          <Detail>
            {isNum(d.n_replications)
              ? t('models.sig.pReps', { p: pValue4dp(d.p_value), n: d.n_replications })
              : t('models.sig.p', { p: pValue4dp(d.p_value) })}
          </Detail>
        )}
        {isNum(d.statistic) && isNum(d.threshold) && (
          <Detail>{t('models.sig.stat', { s: formatNumber(d.statistic, 3), h: formatNumber(d.threshold, 3) })}</Detail>
        )}
        {isNum(d.alarm_days) && d.last_alarm && (
          <Detail>{t('models.sig.alarms', { n: d.alarm_days, date: formatDate(d.last_alarm, i18n.language) })}</Detail>
        )}
        {Array.isArray(d.co_elevated_groups) && d.co_elevated_groups.length > 0 && (
          <Detail>
            {t('models.sig.coElevated', { groups: d.co_elevated_groups.map((g) => String(g)).join(', ') })}
          </Detail>
        )}
      </ul>
    </li>
  )
}

function SpikeRow({ s }: { s: SignalRow }) {
  const { t, i18n } = useTranslation()
  const d = s.details ?? {}
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-line p-2.5 text-sm">
      <Badge tone="neutral" className="font-semibold">
        <Activity className="size-3.5" aria-hidden />
        SPIKE
      </Badge>
      <span className="text-muted tabular-nums">{formatDate(s.date, i18n.language)}</span>
      {s.medicine ? <MedicineName medicine={s.medicine} /> : <span className="font-medium">{s.therapeutic_group}</span>}
      {s.facility && (
        <>
          <span className="text-subtle">·</span>
          <FacilityName facility={s.facility} />
        </>
      )}
      <span className="ml-auto flex flex-wrap items-center gap-1.5 text-xs text-muted tabular-nums">
        {isNum(d.max_z) && <span>{t('models.sig.maxZ', { z: formatNumber(d.max_z, 2) })}</span>}
        {isNum(d.days) && <span>· {t('models.sig.days', { count: d.days })}</span>}
        {Array.isArray(d.detectors) &&
          d.detectors.map((x) => (
            <Badge key={x} tone="outline" className="text-[11px]">
              {x}
            </Badge>
          ))}
      </span>
    </li>
  )
}

export function RecentSignals({ outbreakLimit = 8, spikeLimit = 5 }: { outbreakLimit?: number; spikeLimit?: number }) {
  const { t } = useTranslation()
  const outbreaks = useSignals({ kind: 'OUTBREAK', limit: outbreakLimit })
  const spikes = useSignals({ kind: 'SPIKE', limit: spikeLimit })
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted">{t('models.sig.hint')}</p>
      <section aria-labelledby="sig-outbreaks">
        <h3 id="sig-outbreaks" className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
          {t('models.sig.outbreaks')}
        </h3>
        {outbreaks.isLoading ? (
          <SkeletonText lines={3} />
        ) : outbreaks.isError ? (
          <ErrorState compact error={outbreaks.error} onRetry={() => outbreaks.refetch()} />
        ) : !outbreaks.data?.length ? (
          <EmptyState compact icon={Megaphone} title={t('models.sig.noOutbreaks')} />
        ) : (
          <ul className="space-y-2">
            {outbreaks.data.map((s) => (
              <OutbreakRow key={s.id} s={s} />
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="sig-spikes">
        <h3 id="sig-spikes" className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
          {t('models.sig.spikes')}
        </h3>
        {spikes.isLoading ? (
          <SkeletonText lines={2} />
        ) : spikes.isError ? (
          <ErrorState compact error={spikes.error} onRetry={() => spikes.refetch()} />
        ) : !spikes.data?.length ? (
          <EmptyState compact icon={Activity} title={t('models.sig.noSpikes')} />
        ) : (
          <ul className="space-y-2">
            {spikes.data.map((s) => (
              <SpikeRow key={s.id} s={s} />
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
