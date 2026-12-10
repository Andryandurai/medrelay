// Expiry Radar: totals, a 13-week heat-strip of at-risk batches by expiry week (click filters the table),
// the at-risk batch table with action badges (TRANSFER links to the Studio for that medicine) and a Why panel
// (subject "expiry"). Filters live in the URL: ?facility_id=&medicine_id=&week= and ?item=<row id> (the selected row).
// The page opens on the answer: with no ?item, the highest-value at-risk batch is selected once (on the
// first data) so its Why is visible; KPI cards are neutral; the selected row uses the DataTable's teal edge; rows
// stay on one line (lot no-wrap, facility truncated with a title); the sections enter with mr-stagger.
// Every row ends with an icon-only Trace button (GET /trace/expiry/{row id}); the Why card of the
// selected row has a labelled Trace button too. Trace clicks do not select the row.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { Boxes, CalendarClock, IndianRupee, PackageX, ScanSearch, Timer, X } from 'lucide-react'
import '@/components/expiry/i18n'
import { useExpiry, useFacilities, useMedicines, useSimState } from '@/api/hooks'
import type { ExpiryAction, ExpiryRow } from '@/api/types'
import { ActionBadge } from '@/components/expiry/ActionBadge'
import { ExpiryHeatStrip, mondayOf } from '@/components/expiry/ExpiryHeatStrip'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { KpiCard } from '@/components/KpiCard'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { WhyPanel } from '@/components/WhyPanel'
import { TraceButton } from '@/components/trace'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatDate, formatINR, formatNumber, formatShortDate } from '@/lib/format'

const HORIZON = 90
const ACTIONS: ExpiryAction[] = ['USE_FIRST', 'TRANSFER', 'RETURN', 'WRITE_OFF', 'NONE']

function numParam(v: string | null): number | undefined {
  const n = v ? Number(v) : NaN
  return Number.isFinite(n) && n > 0 ? n : undefined
}

export default function Expiry() {
  const { t, i18n } = useTranslation()
  const [params, setParams] = useSearchParams()
  const facilityId = numParam(params.get('facility_id'))
  const medicineId = numParam(params.get('medicine_id'))
  const week = params.get('week')
  const [action, setAction] = useState<string>('')
  const [onlyAtRisk, setOnlyAtRisk] = useState(true)
  // ?item=<expiry row id> is the selected row (from a briefing or alert link, a click, or the default below).
  const selectedId = numParam(params.get('item')) ?? null

  const sim = useSimState()
  const facilities = useFacilities()
  const medicines = useMedicines()
  const q = useExpiry({ horizon: HORIZON, facility_id: facilityId, medicine_id: medicineId }, { keepPrevious: true })
  const data = q.data

  const setParam = (key: string, value: string | null) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (value) next.set(key, value)
        else next.delete(key)
        return next
      },
      { replace: true },
    )
  }

  const atRiskItems = useMemo(
    () => (data?.items ?? []).filter((r) => r.units_at_risk > 0 || r.action !== 'NONE'),
    [data],
  )
  const rows = useMemo(() => {
    let list = onlyAtRisk ? atRiskItems : (data?.items ?? [])
    if (week) list = list.filter((r) => mondayOf(r.expiry_week || r.expiry_date) === week)
    if (action) list = list.filter((r) => r.action === action)
    return list
  }, [data, atRiskItems, onlyAtRisk, week, action])

  // Open on the answer: on the first data, with no ?item, select the highest-value at-risk batch (once only, so a
  // later filter or deselection is never overridden).
  const defaulted = useRef(selectedId !== null)
  useEffect(() => {
    if (defaulted.current || !data) return
    defaulted.current = true
    const top = [...atRiskItems].sort((a, b) => b.value_at_risk_inr - a.value_at_risk_inr)[0]
    if (top) setParam('item', String(top.id))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one-time default (ref guard); `setParam` is rebuilt each render
  }, [data, atRiskItems])

  const startIso = sim.data?.current_sim_date ?? data?.items[0]?.expiry_date ?? null
  const selected = rows.find((r) => r.id === selectedId) ?? null
  const batchesAtRisk = (data?.items ?? []).filter((r) => r.units_at_risk > 0).length

  const traceWhat = (r: ExpiryRow) =>
    `${t('expiry.lot')} ${r.lot_no} · ${r.medicine.display_name || r.medicine.name} · ${r.facility.name}`

  const columns: Column<ExpiryRow>[] = [
    {
      key: 'medicine',
      header: t('expiry.medicine'),
      cell: (r) => <MedicineName medicine={r.medicine} facilityId={r.facility.id} showMeta />,
      sortValue: (r) => r.medicine.display_name,
      className: 'max-w-64',
    },
    {
      key: 'facility',
      header: t('expiry.facility'),
      cell: (r) => (
        <span
          className="block max-w-56 truncate"
          title={r.facility.label ? `${r.facility.label} · ${r.facility.name}` : r.facility.name}
        >
          <FacilityName facility={r.facility} />
        </span>
      ),
      sortValue: (r) => r.facility.name,
      className: 'max-w-56',
    },
    {
      key: 'lot',
      header: t('expiry.lot'),
      cell: (r) => <span className="font-mono text-xs whitespace-nowrap">{r.lot_no}</span>,
    },
    {
      key: 'expires',
      header: t('expiry.expires'),
      cell: (r) => (
        <span className="whitespace-nowrap">
          {formatDate(r.expiry_date, i18n.language)}{' '}
          <span className="text-xs text-subtle">{t('expiry.inDays', { days: r.days_to_expiry })}</span>
        </span>
      ),
      sortValue: (r) => r.days_to_expiry,
    },
    {
      key: 'on_hand',
      header: t('expiry.onHand'),
      cell: (r) => <span className="tabular-nums">{formatNumber(r.qty_on_hand)}</span>,
      sortValue: (r) => r.qty_on_hand,
      align: 'right',
    },
    {
      key: 'used',
      header: t('expiry.usedBefore'),
      cell: (r) => <span className="tabular-nums">{formatNumber(r.expected_consumed_before_expiry)}</span>,
      sortValue: (r) => r.expected_consumed_before_expiry,
      align: 'right',
    },
    {
      key: 'at_risk',
      header: t('expiry.atRisk'),
      cell: (r) => <span className="font-semibold tabular-nums">{formatNumber(r.units_at_risk)}</span>,
      sortValue: (r) => r.units_at_risk,
      align: 'right',
    },
    {
      key: 'value',
      header: t('expiry.value'),
      cell: (r) => <span className="font-semibold tabular-nums">{formatINR(r.value_at_risk_inr)}</span>,
      sortValue: (r) => r.value_at_risk_inr,
      align: 'right',
    },
    {
      key: 'action',
      header: t('expiry.action'),
      cell: (r) => <ActionBadge action={r.action} medicine={r.medicine} />,
      sortValue: (r) => r.action,
    },
    {
      key: 'trace',
      header: <span className="sr-only">{t('trace.button')}</span>,
      cell: (r) => <TraceButton type="expiry" id={r.id} iconOnly what={traceWhat(r)} className="-my-2" />,
      align: 'right',
    },
  ]

  const facilityOptions = (facilities.data ?? []).map((f) => ({
    value: f.id,
    label: f.label ? `${f.label} · ${f.name}` : f.name,
  }))
  const medicineOptions = (medicines.data ?? []).map((m) => ({ value: m.id, label: m.display_name || m.name }))
  const filtered = !!(facilityId || medicineId || week || action)

  return (
    <>
      <PageHeader
        title={t('nav.expiry')}
        icon={CalendarClock}
        description={t('expiry.description')}
        actions={
          <>
            <Select
              aria-label={t('expiry.facility')}
              className="w-56"
              placeholder={t('expiry.allFacilities')}
              options={facilityOptions}
              value={facilityId ?? ''}
              onChange={(e) => setParam('facility_id', e.target.value || null)}
            />
            <Select
              aria-label={t('expiry.medicine')}
              className="w-64"
              placeholder={t('expiry.allMedicines')}
              options={medicineOptions}
              value={medicineId ?? ''}
              onChange={(e) => setParam('medicine_id', e.target.value || null)}
            />
          </>
        }
      />

      {q.isError && !data ? (
        <div className="rounded-xl border border-line bg-surface">
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        </div>
      ) : (
        <div className="mr-stagger space-y-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard
              label={t('expiry.valueAtRisk')}
              value={data?.value_at_risk_30d_inr}
              format={(n) => formatINR(n, { compact: true })}
              hint={t('expiry.horizonHint', { days: 30 })}
              icon={Timer}
              tone="neutral"
              loading={q.isLoading}
            />
            <KpiCard
              label={t('expiry.valueAtRisk')}
              value={data?.total_value_at_risk_inr}
              format={(n) => formatINR(n, { compact: true })}
              hint={t('expiry.horizonHint', { days: data?.horizon_days ?? HORIZON })}
              icon={IndianRupee}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('expiry.unitsAtRisk')}
              value={data?.total_units_at_risk}
              hint={t('expiry.horizonHint', { days: data?.horizon_days ?? HORIZON })}
              icon={PackageX}
              loading={q.isLoading}
            />
            <KpiCard
              label={t('expiry.batchesAtRisk')}
              value={data ? batchesAtRisk : undefined}
              icon={Boxes}
              loading={q.isLoading}
            />
          </div>

          <SectionCard
            title={t('expiry.timeline')}
            description={t('expiry.timelineHint')}
            actions={
              week ? (
                <Button size="sm" variant="outline" onClick={() => setParam('week', null)}>
                  <X className="size-4" aria-hidden />
                  {t('expiry.clearWeek')}
                </Button>
              ) : undefined
            }
          >
            {q.isLoading || !startIso ? (
              <Skeleton className="h-24 w-full" />
            ) : (
              <ExpiryHeatStrip
                items={atRiskItems}
                startIso={startIso}
                selected={week}
                onSelect={(w) => setParam('week', w)}
              />
            )}
          </SectionCard>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <SectionCard
              className="xl:col-span-2"
              title={t('expiry.table')}
              description={
                <>
                  {t('expiry.rows', { count: rows.length })}
                  {week && ` · ${t('expiry.filteredWeek', { date: formatShortDate(week, i18n.language) })}`}
                  {' · '}
                  {t('expiry.tableHint')}
                </>
              }
              bodyClassName="p-0"
              actions={
                <>
                  <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 accent-[var(--mr-brand)]"
                      checked={onlyAtRisk}
                      onChange={(e) => setOnlyAtRisk(e.target.checked)}
                    />
                    {t('expiry.onlyAtRisk')}
                  </label>
                  <Select
                    aria-label={t('expiry.action')}
                    className="w-44"
                    placeholder={t('expiry.allActions')}
                    options={ACTIONS.map((a) => ({ value: a, label: t(`expiry.act.${a}`) }))}
                    value={action}
                    onChange={(e) => setAction(e.target.value)}
                  />
                </>
              }
            >
              <DataTable
                columns={columns}
                rows={data ? rows : undefined}
                rowKey={(r) => r.id}
                loading={q.isLoading}
                error={q.isError ? q.error : undefined}
                onRetry={() => q.refetch()}
                onRowClick={(r) => setParam('item', String(r.id))}
                selectedKey={selected?.id ?? null}
                initialSort={{ key: 'value', dir: 'desc' }}
                caption={t('expiry.table')}
                stickyHeader
                empty={
                  <EmptyState
                    icon={CalendarClock}
                    title={filtered ? t('expiry.emptyFiltered') : t('expiry.emptyTitle')}
                    description={filtered ? undefined : t('expiry.emptyBody')}
                  />
                }
              />
            </SectionCard>

            <SectionCard
              title={t('expiry.whyTitle')}
              className="xl:sticky xl:top-20 xl:self-start"
              actions={selected ? <TraceButton type="expiry" id={selected.id} what={traceWhat(selected)} /> : undefined}
            >
              {selected ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <MedicineName medicine={selected.medicine} />
                    <span className="text-subtle">·</span>
                    <FacilityName facility={selected.facility} />
                    <ActionBadge action={selected.action} medicine={selected.medicine} />
                  </div>
                  <WhyPanel subject_type="expiry" subject_id={selected.id} compact />
                </div>
              ) : (
                <EmptyState compact icon={ScanSearch} title={t('expiry.selectRow')} />
              )}
            </SectionCard>
          </div>
        </div>
      )}
    </>
  )
}
