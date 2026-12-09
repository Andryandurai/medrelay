// ModelCard: forecast model metrics for one facility x medicine series (ForecastOut.model).
// Props: model (ForecastOut['model']), className. Shows demand class, model, MASE, WAPE, P90 coverage,
// beats-naive and a low-confidence warning. All values come from the API.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleX, TriangleAlert } from 'lucide-react'
import type { ForecastModel } from '@/api/types'
import { formatNumber, formatPercent, formatSignedPercent } from '@/lib/format'
import { cn } from '@/lib/utils'

function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-subtle" title={hint}>
        {label}
      </dt>
      <dd className="mt-0.5 truncate text-sm font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

export function ModelCard({ model, className }: { model: ForecastModel | null | undefined; className?: string }) {
  const { t } = useTranslation()
  if (!model) return <p className={cn('text-sm text-muted', className)}>{t('forecast.noModel')}</p>
  return (
    <div className={cn('space-y-3', className)}>
      {model.low_confidence && (
        <p className="flex items-start gap-2 rounded-lg bg-medium-soft px-3 py-2 text-sm text-medium-fg">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t('forecast.lowConfidence')}
        </p>
      )}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3">
        <Stat label={t('forecast.demandClass')} value={model.demand_class} />
        <Stat label={t('forecast.model')} value={model.name} />
        <Stat label={t('forecast.mase')} value={formatNumber(model.mase, 2)} hint={t('forecast.maseHint')} />
        <Stat label={t('forecast.wape')} value={formatPercent(model.wape)} />
        <Stat label={t('forecast.p90Coverage')} value={formatPercent(model.p90_coverage)} />
        <Stat
          label={t('forecast.beatsNaive')}
          value={
            <span className="inline-flex items-center gap-1">
              {model.beats_naive ? (
                <CircleCheck className="size-4 text-low" aria-hidden />
              ) : (
                <CircleX className="size-4 text-subtle" aria-hidden />
              )}
              {model.beats_naive ? t('forecast.yes') : t('forecast.no')}
            </span>
          }
        />
        <Stat label={t('forecast.trend')} value={formatSignedPercent(model.trend_pct)} />
        <Stat label={t('forecast.seasonal')} value={formatNumber(model.seasonal_factor, 2)} />
      </dl>
    </div>
  )
}
