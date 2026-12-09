// SignalsPanel: spike/outbreak detector quality (precision, recall, injected events, signals raised) and the most
// recent signals from GET /models/metrics. Props: evalData (ModelsOut['spike_eval']), signals (ModelSignal[]), max?.
import { useTranslation } from 'react-i18next'
import { Activity, Megaphone } from 'lucide-react'
import type { ModelSignal, ModelsOut } from '@/api/types'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/ui/states'
import { formatDate, formatNumber, formatPercent } from '@/lib/format'

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-surface-2 p-3">
      <p className="text-xs text-muted">{label}</p>
      <p className="mt-0.5 text-xl font-semibold tabular-nums">{value}</p>
    </div>
  )
}

export function SignalsPanel({
  evalData,
  signals,
  max = 8,
}: {
  evalData: ModelsOut['spike_eval']
  signals: ModelSignal[]
  max?: number
}) {
  const { t, i18n } = useTranslation()
  return (
    <div className="space-y-4">
      {evalData ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label={t('models.precision')} value={formatPercent(evalData.precision)} />
          <Stat label={t('models.recall')} value={formatPercent(evalData.recall)} />
          <Stat label={t('models.events')} value={formatNumber(evalData.n_events)} />
          <Stat label={t('models.signalsCount')} value={formatNumber(evalData.n_signals)} />
        </div>
      ) : (
        <p className="text-sm text-muted">{t('models.noSpikeEval')}</p>
      )}
      <div>
        <h3 className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">{t('models.recentSignals')}</h3>
        {signals.length === 0 ? (
          <EmptyState compact icon={Activity} title={t('models.noSignals')} />
        ) : (
          <ul className="space-y-2">
            {signals.slice(0, max).map((s, i) => (
              <li key={`${s.kind}-${s.date}-${i}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-line p-2.5 text-sm">
                <Badge tone={s.kind === 'OUTBREAK' ? 'high' : 'medium'} className="font-semibold">
                  {s.kind === 'OUTBREAK' ? <Megaphone className="size-3.5" aria-hidden /> : <Activity className="size-3.5" aria-hidden />}
                  {s.kind}
                </Badge>
                <span className="text-muted tabular-nums">{formatDate(s.date, i18n.language)}</span>
                {s.medicine ? <MedicineName medicine={s.medicine} /> : <span className="font-medium">{s.therapeutic_group}</span>}
                {s.facility && (
                  <>
                    <span className="text-subtle">·</span>
                    <FacilityName facility={s.facility} />
                  </>
                )}
                <span className="ml-auto text-xs text-subtle tabular-nums">
                  {t('models.score', { score: formatNumber(s.score, 2) })}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
