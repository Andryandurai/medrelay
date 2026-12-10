// Medicine detail: /medicine/:facilityId/:medicineId
// Header (RiskChip, days of cover, stockout range), forecast chart (history bars, P50 forecast + P10-P90 band,
// projected stock to a stockout marker, incoming shipments, today line), Why panel for the risk subject,
// model card, FEFO batches table and recommended actions. Every number comes from the API.
// Stat tiles use the shared metric scale (text-metric-sm); the h1 shows the full medicine name
// ('Medicine X · ...'); the forecast and Why cards are guided-demo targets ('forecast', 'why').
// A Trace button next to the risk chip (GET /trace/risk/{id}) and on the forecast card
// (GET /trace/forecast/{f}:{m}); the What-if panel (GET /whatif/risk, data-tour 'tour-whatif') under the forecast;
// the backtest card (GET /models/backtest, data-tour 'tour-forecast-backtest') with a link to the Models viewer.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ArrowLeft,
  Boxes,
  BrainCircuit,
  CalendarClock,
  ChartLine,
  Lightbulb,
  ListChecks,
  Pill,
  Truck,
} from 'lucide-react'
import { useForecast, useRisks } from '@/api/hooks'
import '@/components/command/strings'
import { CoverRibbon } from '@/components/CoverRibbon'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { PageHeader } from '@/components/PageHeader'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { WhyPanel } from '@/components/WhyPanel'
import { BatchesTable } from '@/components/forecast/BatchesTable'
import { ForecastChart } from '@/components/forecast/ForecastChart'
import { stockoutDateP50 } from '@/components/forecast/forecastData'
import { ModelCard } from '@/components/forecast/ModelCard'
import { RecommendedActions } from '@/components/forecast/RecommendedActions'
import { BacktestCard } from '@/components/forecast/BacktestCard'
import { TraceButton } from '@/components/trace'
import { WhatIfPanel } from '@/components/whatif/WhatIfPanel'
import { Button } from '@/components/ui/button'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatDayRange, formatDays, formatNumber, unitLabel } from '@/lib/format'

function HeaderStat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-line bg-surface px-4 py-3 shadow-card">
      <p className="text-xs font-medium text-muted">{label}</p>
      <div className="mt-1 text-metric-sm tabular-nums [&_p]:tracking-normal">{children}</div>
    </div>
  )
}

export default function MedicineDetail() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const params = useParams()
  const fid = Number(params.facilityId)
  const mid = Number(params.medicineId)
  const valid = Number.isInteger(fid) && Number.isInteger(mid) && fid > 0 && mid > 0

  const fq = useForecast(valid ? fid : undefined, valid ? mid : undefined, 120)
  // The risk subject for the Why panel comes from /risks?facility_id&medicine_id (falls back to forecast.risk).
  const rq = useRisks({ facility_id: fid, medicine_id: mid, limit: 1 }, { enabled: valid })
  const f = fq.data
  const risk = rq.data?.[0] ?? f?.risk ?? null
  const riskId = risk?.id ?? null
  const stockoutDate = f ? stockoutDateP50(f) : (risk?.stockout_date_p50 ?? null)
  const lang = i18n.language
  const what = f ? `${f.facility.name} × ${f.medicine.display_name || f.medicine.name}` : undefined

  if (!valid) {
    return (
      <EmptyState
        title={t('common.notFound')}
        action={
          <Link to="/" className="font-medium text-brand-ink hover:underline">
            {t('common.backHome')}
          </Link>
        }
      />
    )
  }

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="ghost"
              size="sm"
              className="-ml-2"
              onClick={() => (window.history.length > 1 ? navigate(-1) : navigate('/'))}
            >
              <ArrowLeft className="size-4" aria-hidden />
              {t('forecast.back')}
            </Button>
            {f ? <FacilityName facility={f.facility} /> : fq.isLoading ? <Skeleton className="h-4 w-32" /> : null}
          </div>
        }
        icon={Pill}
        docTitle={what}
        title={
          f ? (
            <MedicineName medicine={f.medicine} showMeta full />
          ) : fq.isLoading ? (
            <Skeleton className="h-7 w-64" />
          ) : (
            t('nav.medicine')
          )
        }
        actions={
          f || risk ? (
            <>
              {/* Own wrapper (no layout effect): the chip stays a block whose whole text is the level (e2e checks it). */}
              <div className="contents">
                <RiskChip level={risk?.level ?? null} />
              </div>
              {riskId !== null && <TraceButton type="risk" id={riskId} what={what} />}
            </>
          ) : undefined
        }
      />

      {fq.isError ? (
        <ErrorState error={fq.error} onRetry={() => fq.refetch()} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {fq.isLoading && !f ? (
              Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-[78px] rounded-xl" />)
            ) : (
              <>
                <HeaderStat label={t('forecast.daysOfCover')}>
                  <span>{formatDays(risk?.days_of_cover ?? null)}</span>
                  <CoverRibbon
                    className="mt-1.5"
                    days_of_cover={risk?.days_of_cover ?? null}
                    lead_time_days={risk?.lead_time_days ?? null}
                    level={risk?.level ?? null}
                    showLabel={false}
                  />
                </HeaderStat>
                <HeaderStat label={t('forecast.stockoutRange')}>
                  {risk ? formatDayRange(risk.days_p10, risk.days_p90) : '—'}
                  <p className="text-xs font-normal text-muted">
                    {stockoutDate
                      ? `${t('forecast.stockoutP50')}: ${formatDate(stockoutDate, lang)}`
                      : t('command.noStockout')}
                  </p>
                </HeaderStat>
                <HeaderStat label={t('forecast.onHand')}>
                  {formatNumber(risk?.on_hand ?? null)}
                  {f && risk && (
                    <span className="ml-1 text-xs font-normal tracking-normal text-muted">
                      {unitLabel(f.medicine.unit, risk.on_hand)}
                    </span>
                  )}
                  <p className="text-xs font-normal text-muted">
                    {t('forecast.incoming')}: {formatNumber(risk?.incoming_qty ?? null)}
                  </p>
                </HeaderStat>
                <HeaderStat label={t('forecast.leadTime')}>
                  {formatDays(risk?.lead_time_days ?? null)}
                  <p className="text-xs font-normal text-muted">
                    P50 {formatNumber(risk?.daily_p50 ?? null, 1)} {t('forecast.unitsPerDay')}
                  </p>
                </HeaderStat>
              </>
            )}
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:items-start">
            <SectionCard
              tourId="forecast"
              title={t('forecast.chartTitle')}
              icon={ChartLine}
              description={t('forecast.chartDesc')}
              actions={f ? <TraceButton type="forecast" id={`${fid}:${mid}`} what={what} /> : undefined}
            >
              {fq.isLoading && !f ? (
                <Skeleton className="h-[480px] w-full" />
              ) : f && (f.history.length || f.forecast.length || f.projected_stock.length) ? (
                <ForecastChart data={f} />
              ) : (
                <EmptyState compact icon={CalendarClock} title={t('forecast.noForecast')} />
              )}
              {f && f.incoming.length > 0 && (
                <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                  <Truck className="size-4 text-brand" aria-hidden />
                  <span className="font-medium text-ink">{t('forecast.incoming')}:</span>
                  {f.incoming.map((i, k) => (
                    <span key={`${i.date}-${k}`} className="tabular-nums">
                      {formatDate(i.date, lang)} +{formatNumber(i.qty)}
                      {i.source ? ` (${i.source})` : ''}
                    </span>
                  ))}
                </p>
              )}
            </SectionCard>

            <SectionCard tourId="why" title={t('forecast.whyTitle')} icon={Lightbulb} className="overflow-x-clip">
              {rq.isLoading && !f ? (
                <SkeletonText lines={5} />
              ) : riskId !== null ? (
                <WhyPanel subject_type="risk" subject_id={riskId} />
              ) : (
                <p className="text-sm text-muted">{t('forecast.noRisk')}</p>
              )}
            </SectionCard>
          </div>

          {/* Mounted once the forecast is in: a 403 (another facility's series) then sends no extra requests. */}
          {f && <WhatIfPanel facilityId={fid} medicineId={mid} unit={f.medicine.unit} />}

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:items-start">
            <div className="min-w-0 space-y-5">
              <SectionCard
                title={t('forecast.batchesTitle')}
                icon={Boxes}
                description={t('forecast.batchesDesc')}
                bodyClassName="p-0"
              >
                <BatchesTable batches={f?.batches} loading={fq.isLoading} />
              </SectionCard>
              {f && <BacktestCard facilityId={fid} medicineId={mid} />}
            </div>

            <div className="space-y-5">
              <SectionCard title={t('forecast.actionsTitle')} icon={ListChecks}>
                <RecommendedActions facilityId={fid} medicineId={mid} batches={f?.batches} />
              </SectionCard>
              <SectionCard title={t('forecast.modelTitle')} icon={BrainCircuit} description={t('forecast.modelDesc')}>
                {fq.isLoading && !f ? <SkeletonText lines={4} /> : <ModelCard model={f?.model} />}
              </SectionCard>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
