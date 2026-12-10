// Facility page: /facilities/:id
// Header: type, block, cold chain (+ fridge status), data-freshness badge, active scenario label, risk counts and
// value at expiry risk (GET /facilities/{id}, /sim/state). Inventory table from GET /inventory?facility_id= with
// CoverRibbon + RiskChip; each row opens /medicine/:facilityId/:medicineId.
// Numeric facts (value at risk, risk counts) use the shared metric scale (text-metric-sm); quantities
// carry their unit via unitLabel ('40 tablets').
// A "Data trust" card (GET /quality/summary + /quality/issues?facility_id=) under the facts: score
// out of 100, counts by severity, plain explanation + the API's formula, the latest run's issues and an honest note.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  Building2,
  CircleCheck,
  Clock,
  FlaskConical,
  Package,
  Snowflake,
  SnowflakeIcon,
  TriangleAlert,
} from 'lucide-react'
import { useFacility, useInventory, useSimState } from '@/api/hooks'
import type { InventoryRow, Level } from '@/api/types'
import { LEVELS } from '@/api/types'
import '@/components/command/strings'
import { FacilityDataTrust } from '@/components/command/DataTrust'
import { CoverRibbon } from '@/components/CoverRibbon'
import { DataTable, type Column } from '@/components/DataTable'
import { MedicineName } from '@/components/EntityName'
import { PageHeader } from '@/components/PageHeader'
import { RiskChip, levelRank } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatDays, formatINR, formatNumber, unitLabel } from '@/lib/format'

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-subtle">{label}</dt>
      <dd className="mt-0.5 flex flex-wrap items-center gap-1.5 text-sm font-medium">{children}</dd>
    </div>
  )
}

export default function Facility() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { id } = useParams()
  const fid = Number(id)
  const valid = Number.isInteger(fid) && fid > 0
  const fq = useFacility(valid ? fid : undefined)
  const iq = useInventory({ facility_id: fid }, { enabled: valid })
  const sim = useSimState()
  const f = fq.data
  const lang = i18n.language

  if (!valid) {
    return (
      <EmptyState
        title={t('facilityPage.notFound')}
        action={
          <Link to="/" className="font-medium text-brand-ink hover:underline">
            {t('common.backHome')}
          </Link>
        }
      />
    )
  }

  const activeScenarios = (sim.data?.scenarios ?? []).filter(
    (s) => s.active || sim.data?.active_scenarios?.includes(s.key),
  )

  const cols: Column<InventoryRow>[] = [
    {
      key: 'medicine',
      header: t('facilityPage.col.medicine'),
      cell: (r) => (
        <span className="flex max-w-[22rem] min-w-48 items-center gap-2">
          <MedicineName medicine={r.medicine} showMeta />
          {r.idle && <Badge tone="outline">{t('facilityPage.idle')}</Badge>}
        </span>
      ),
      sortValue: (r) => r.medicine.display_name || r.medicine.name,
    },
    {
      key: 'onHand',
      header: t('facilityPage.col.onHand'),
      align: 'right',
      cell: (r) => (
        <span className="whitespace-nowrap tabular-nums">
          {formatNumber(r.on_hand)} <span className="text-xs text-muted">{unitLabel(r.medicine.unit, r.on_hand)}</span>
        </span>
      ),
      sortValue: (r) => r.on_hand,
    },
    {
      key: 'daily',
      header: t('facilityPage.col.daily'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatNumber(r.daily_p50, 1)}</span>,
      sortValue: (r) => r.daily_p50,
    },
    {
      key: 'cover',
      header: t('facilityPage.col.cover'),
      cell: (r) => (
        <CoverRibbon days_of_cover={r.days_of_cover} lead_time_days={r.lead_time_days} level={r.risk_level} />
      ),
      sortValue: (r) => r.days_of_cover,
    },
    {
      key: 'lead',
      header: t('facilityPage.col.lead'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatDays(r.lead_time_days)}</span>,
      sortValue: (r) => r.lead_time_days,
    },
    {
      key: 'earliest',
      header: t('facilityPage.col.earliest'),
      cell: (r) => {
        const e = [...r.batches].sort((a, b) => a.expiry_date.localeCompare(b.expiry_date))[0]
        return (
          <span className="block leading-tight whitespace-nowrap">
            <span className="tabular-nums">{e ? formatDate(e.expiry_date, lang) : '—'}</span>
            <span className="block text-xs text-muted">
              {t('facilityPage.batchCount', { count: r.batches.length })}
            </span>
          </span>
        )
      },
      sortValue: (r) => [...r.batches].map((b) => b.expiry_date).sort()[0] ?? null,
    },
    {
      key: 'risk',
      header: t('facilityPage.col.risk'),
      cell: (r) => <RiskChip level={r.risk_level} size="sm" />,
      sortValue: (r) => levelRank(r.risk_level),
    },
  ]

  return (
    <div className="space-y-5">
      <PageHeader
        icon={Building2}
        eyebrow={t('nav.facility')}
        docTitle={f?.name}
        title={
          f ? (
            <span className="inline-flex items-center gap-2">
              {f.label && (
                <span className="inline-flex size-7 items-center justify-center rounded-md bg-brand text-sm font-bold text-brand-fg">
                  {f.label}
                </span>
              )}
              {f.name}
            </span>
          ) : fq.isLoading ? (
            <Skeleton className="h-7 w-64" />
          ) : (
            `${t('nav.facility')} #${fid}`
          )
        }
        description={t('facilityPage.description')}
        actions={f ? <RiskChip level={f.worst_level} /> : undefined}
      />

      {fq.isError ? (
        <ErrorState error={fq.error} onRetry={() => fq.refetch()} />
      ) : (
        <section aria-label={t('nav.facility')} className="rounded-xl border border-line bg-surface p-4 shadow-card">
          {fq.isLoading || !f ? (
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              {Array.from({ length: 6 }, (_, i) => (
                <Skeleton key={i} className="h-10" />
              ))}
            </div>
          ) : (
            <dl className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <Fact label={t('facilityPage.type')}>
                {t(`command.facilityType.${f.type}`, { defaultValue: f.type })}
                <span className="text-xs text-subtle">{f.code}</span>
              </Fact>
              <Fact label={t('facilityPage.block')}>{f.block ?? '—'}</Fact>
              <Fact label={t('facilityPage.coldChain')}>
                {f.has_cold_chain ? (
                  <Badge tone={f.fridge_online ? 'brand' : 'high'}>
                    {f.fridge_online ? (
                      <Snowflake className="size-3.5" aria-hidden />
                    ) : (
                      <TriangleAlert className="size-3.5" aria-hidden />
                    )}
                    {f.fridge_online ? t('command.drawer.fridgeOnline') : t('command.drawer.fridgeOffline')}
                  </Badge>
                ) : (
                  <Badge tone="neutral">
                    <SnowflakeIcon className="size-3.5 opacity-50" aria-hidden />
                    {t('command.drawer.noColdChain')}
                  </Badge>
                )}
              </Fact>
              <Fact label={t('facilityPage.freshness')}>
                <Badge tone={f.freshness === 'STALE' ? 'medium' : 'low'}>
                  {f.freshness === 'STALE' ? (
                    <Clock className="size-3.5" aria-hidden />
                  ) : (
                    <CircleCheck className="size-3.5" aria-hidden />
                  )}
                  {f.freshness === 'STALE' ? t('facilityPage.stale') : t('facilityPage.fresh')}
                </Badge>
                <span className="text-xs font-normal text-muted">
                  {typeof f.freshness_days === 'number'
                    ? t('facilityPage.daysOld', { count: f.freshness_days })
                    : f.last_data_update
                      ? t('facilityPage.lastUpdate', { date: formatDate(f.last_data_update, lang) })
                      : ''}
                </span>
              </Fact>
              <Fact label={t('facilityPage.scenario')}>
                {sim.isLoading ? (
                  <Skeleton className="h-5 w-24" />
                ) : activeScenarios.length ? (
                  activeScenarios.map((s) => (
                    <Badge key={s.key} tone="medium">
                      <FlaskConical className="size-3.5" aria-hidden />
                      {s.name}
                    </Badge>
                  ))
                ) : (
                  <span className="text-muted">{t('facilityPage.baseline')}</span>
                )}
              </Fact>
              <Fact label={t('facilityPage.valueAtRisk')}>
                <span className="text-metric-sm tabular-nums">{formatINR(f.value_at_risk_inr, { compact: true })}</span>
              </Fact>
              <div className="col-span-2 md:col-span-3 xl:col-span-6">
                <dt className="sr-only">{t('command.drawer.riskCounts')}</dt>
                <dd className="flex flex-wrap items-center gap-2">
                  {LEVELS.map((l: Level) => (
                    <span key={l} className="inline-flex items-center gap-1 text-sm">
                      <RiskChip level={l} size="sm" />
                      <span className="text-metric-sm tabular-nums">{formatNumber(f.risk_counts?.[l] ?? 0)}</span>
                    </span>
                  ))}
                </dd>
              </div>
            </dl>
          )}
        </section>
      )}

      <FacilityDataTrust facilityId={fid} />

      <SectionCard
        title={t('facilityPage.inventoryTitle')}
        icon={Package}
        description={t('facilityPage.inventoryDesc')}
        bodyClassName="p-0"
      >
        <DataTable
          columns={cols}
          rows={iq.data}
          rowKey={(r) => `${r.facility.id}-${r.medicine.id}`}
          loading={iq.isLoading}
          error={iq.isError ? iq.error : undefined}
          onRetry={() => iq.refetch()}
          onRowClick={(r) => navigate(`/medicine/${r.facility.id}/${r.medicine.id}`)}
          initialSort={{ key: 'risk', dir: 'asc' }}
          caption={t('facilityPage.inventoryTitle')}
          empty={<EmptyState compact icon={Package} title={t('facilityPage.inventoryEmpty')} />}
          stickyHeader
        />
      </SectionCard>
    </div>
  )
}
