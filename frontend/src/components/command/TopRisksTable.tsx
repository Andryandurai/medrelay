// TopRisksTable (Command Centre): GET /risks?limit= sorted by urgency. Columns: facility, medicine, days-of-cover
// ribbon, stockout range P10-P90 (days) with the P50 date, VED, RiskChip and a "Why" button that opens the
// WhyPanel in a drawer. Row click -> /medicine/:facilityId/:medicineId.
// Props: limit? (default 10), facilityId? (focus filter), className.
// Next to "Why", an icon-only Trace button (GET /trace/risk/{id}); its clicks do not open the row.
// The VED column uses the shared VedBadge (same look as everywhere else).
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight, HelpCircle, ShieldAlert } from 'lucide-react'
import { useRisks } from '@/api/hooks'
import type { RiskRow } from '@/api/types'
import { CoverRibbon } from '@/components/CoverRibbon'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName, VedBadge } from '@/components/EntityName'
import { RiskChip, levelRank } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { WhyPanel } from '@/components/WhyPanel'
import { TraceButton } from '@/components/trace'
import { Button, buttonClasses } from '@/components/ui/button'
import { Drawer } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/states'
import { formatDate, formatDayRange } from '@/lib/format'
import './strings'

export function TopRisksTable({
  limit = 10,
  facilityId,
  className,
}: {
  limit?: number
  facilityId?: number | null
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const q = useRisks(facilityId ? { limit, facility_id: facilityId } : { limit }, { keepPrevious: true })
  const [why, setWhy] = useState<RiskRow | null>(null)
  const lang = i18n.language

  const cols: Column<RiskRow>[] = [
    {
      key: 'medicine',
      header: `${t('command.col.medicine')} · ${t('command.col.facility')}`,
      cell: (r) => (
        <span className="flex max-w-[17rem] min-w-40 flex-col gap-0.5">
          <MedicineName medicine={r.medicine} className="font-medium" />
          {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- only stops the row click; the facility link inside is the control */}
          <span onClick={(e) => e.stopPropagation()} className="min-w-0 text-xs text-muted">
            <FacilityName facility={r.facility} />
          </span>
        </span>
      ),
      sortValue: (r) => r.medicine.display_name || r.medicine.name,
    },
    {
      key: 'cover',
      header: t('command.col.cover'),
      cell: (r) => (
        <CoverRibbon
          className="max-w-44 min-w-28"
          days_of_cover={r.days_of_cover}
          lead_time_days={r.lead_time_days}
          level={r.level}
        />
      ),
      sortValue: (r) => r.days_of_cover,
    },
    {
      key: 'stockout',
      header: t('command.col.stockout'),
      cell: (r) =>
        r.days_p50 === null && r.days_p10 === null ? (
          <span className="text-xs text-muted">{t('command.noStockout')}</span>
        ) : (
          <span className="block leading-tight whitespace-nowrap">
            <span className="tabular-nums">{formatDayRange(r.days_p10, r.days_p90)}</span>
            {r.stockout_date_p50 && (
              <span className="block text-xs text-muted tabular-nums">P50 {formatDate(r.stockout_date_p50, lang)}</span>
            )}
          </span>
        ),
      sortValue: (r) => r.days_p50 ?? r.days_p10 ?? 9999,
    },
    {
      key: 'ved',
      header: t('command.col.ved'),
      align: 'center',
      cell: (r) => <VedBadge ved={r.medicine.ved_class} />,
      sortValue: (r) => ({ V: 0, E: 1, D: 2 })[r.medicine.ved_class] ?? 3,
    },
    {
      key: 'risk',
      header: t('command.col.risk'),
      cell: (r) => <RiskChip level={r.level} size="sm" />,
      sortValue: (r) => levelRank(r.level) * 1e6 - r.sort_score,
    },
    {
      key: 'why',
      header: <span className="sr-only">{t('command.col.why')}</span>,
      align: 'right',
      cell: (r) => (
        <span className="inline-flex items-center justify-end gap-0.5">
          <Button
            variant="ghost"
            size="sm"
            aria-label={`${t('actions.why')} ${r.medicine.name} · ${r.facility.name}`}
            onClick={(e) => {
              e.stopPropagation()
              setWhy(r)
            }}
          >
            <HelpCircle className="size-4" aria-hidden />
            {t('actions.why')}
          </Button>
          <TraceButton
            type="risk"
            id={r.id}
            iconOnly
            what={`${r.facility.name} × ${r.medicine.display_name || r.medicine.name}`}
            className="-my-1"
          />
        </span>
      ),
    },
  ]

  return (
    <SectionCard
      id="top-risks"
      title={t('command.risksTitle')}
      icon={ShieldAlert}
      description={t('command.risksDesc')}
      className={className}
      bodyClassName="p-0"
    >
      <DataTable
        columns={cols}
        rows={q.data}
        rowKey={(r) => r.id}
        loading={q.isLoading}
        error={q.isError ? q.error : undefined}
        onRetry={() => q.refetch()}
        onRowClick={(r) => navigate(`/medicine/${r.facility.id}/${r.medicine.id}`)}
        caption={t('command.risksTitle')}
        empty={<EmptyState compact icon={ShieldAlert} title={t('command.risksEmpty')} />}
        dense
      />
      <Drawer
        open={!!why}
        onClose={() => setWhy(null)}
        title={t('command.whyTitle')}
        width="30rem"
        footer={
          why && (
            <Link
              to={`/medicine/${why.facility.id}/${why.medicine.id}`}
              className={buttonClasses('primary', 'md')}
              onClick={() => setWhy(null)}
            >
              {t('command.openForecast')}
              <ArrowRight className="size-4" aria-hidden />
            </Link>
          )
        }
      >
        {why && (
          <div className="space-y-4 p-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <MedicineName medicine={why.medicine} className="font-semibold" />
              <span className="text-subtle">·</span>
              <FacilityName facility={why.facility} link={false} />
              <RiskChip level={why.level} size="sm" />
            </div>
            <WhyPanel subject_type="risk" subject_id={why.id} />
          </div>
        )}
      </Drawer>
    </SectionCard>
  )
}
