// Availability finder (plan 3, 8.3): search a medicine, optionally "near" a facility (default: the user's facility),
// and list facilities with shareable stock sorted by travel time (GET /availability). "Request transfer" creates a
// USER proposal (POST /proposals) and needs proposal:create. State is kept in the URL (?medicine=&near=) to share.
// UI-POLISH C5: sections enter with the shared stagger; shareable stock shows its plural unit ('240 capsules'); the
// row whose transfer request dialog is open is marked as selected.
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { MapPinned, PackageSearch, Search, Send, Snowflake, TriangleAlert } from 'lucide-react'
import { useAvailability, useFacilities, useMedicines } from '@/api/hooks'
import type { AvailabilityRow, Medicine } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { RequestTransferDialog, type TransferRequest } from '@/components/transfers/RequestTransferDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Label } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { EmptyState } from '@/components/ui/states'
import { Tooltip } from '@/components/ui/tooltip'
import { formatDate, formatKm, formatMinutes, formatNumber, unitLabel } from '@/lib/format'
import { useAuth, useCan } from '@/stores/auth'
import '@/components/studio/i18n'

const num = (v: string | null) => (v && /^\d+$/.test(v) ? Number(v) : undefined)

function medLabel(m: Medicine) {
  return m.label ? `${m.label} · ${m.display_name || m.name}` : m.display_name || m.name
}

export default function Availability() {
  const { t, i18n } = useTranslation()
  const user = useAuth((s) => s.user)
  const canCreate = useCan('proposal:create')
  const [params, setParams] = useSearchParams()
  const medicineId = num(params.get('medicine'))
  const nearParam = params.get('near')
  const nearId = nearParam === 'none' ? undefined : (num(nearParam) ?? user?.facility_id ?? undefined)
  const [search, setSearch] = useState('')
  const [request, setRequest] = useState<TransferRequest | null>(null)

  const meds = useMedicines()
  const facilities = useFacilities()
  const avail = useAvailability({ medicine_id: medicineId, near_facility_id: nearId }, { keepPrevious: true })

  const setParam = (key: string, value: string | undefined) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (value === undefined) next.delete(key)
        else next.set(key, value)
        return next
      },
      { replace: true },
    )

  const sortedMeds = useMemo(
    () =>
      (meds.data ?? [])
        .slice()
        .sort((a, b) => (a.label ?? 'zz').localeCompare(b.label ?? 'zz') || a.name.localeCompare(b.name)),
    [meds.data],
  )
  const q = search.trim().toLowerCase()
  const filteredMeds = q
    ? sortedMeds.filter((m) =>
        [m.name, m.display_name, m.generic_name, m.code, m.label ?? ''].some((s) => s?.toLowerCase().includes(q)),
      )
    : sortedMeds
  const medicine = sortedMeds.find((m) => m.id === medicineId)
  const labelled = sortedMeds.filter((m) => m.label)
  const nearFacility = facilities.data?.find((f) => f.id === nearId)

  const columns: Column<AvailabilityRow>[] = [
    {
      key: 'facility',
      header: t('wf.availability.facility'),
      cell: (r) => (
        <span className="inline-flex flex-wrap items-center gap-1.5">
          <FacilityName facility={r.facility} />
          {r.facility.id === nearId && <Badge tone="outline">{t('wf.availability.self')}</Badge>}
        </span>
      ),
      sortValue: (r) => r.facility.name,
    },
    {
      key: 'shareable',
      header: t('wf.availability.shareable'),
      align: 'right',
      cell: (r) => (
        <span className="font-semibold tabular-nums">
          {formatNumber(r.shareable_units)}
          {medicine && (
            <span className="ml-1 text-xs font-normal text-muted">{unitLabel(medicine.unit, r.shareable_units)}</span>
          )}
        </span>
      ),
      sortValue: (r) => r.shareable_units,
    },
    {
      key: 'onhand',
      header: t('wf.availability.onHand'),
      align: 'right',
      cell: (r) => <span className="tabular-nums text-muted">{formatNumber(r.on_hand)}</span>,
      sortValue: (r) => r.on_hand,
    },
    {
      key: 'distance',
      header: t('wf.availability.distance'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatKm(r.distance_km)}</span>,
      sortValue: (r) => r.distance_km,
    },
    {
      key: 'time',
      header: t('wf.availability.time'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatMinutes(r.travel_minutes)}</span>,
      sortValue: (r) => r.travel_minutes,
    },
    {
      key: 'expiry',
      header: t('wf.availability.earliestExpiry'),
      cell: (r) => <span className="tabular-nums">{formatDate(r.earliest_expiry, i18n.language)}</span>,
      sortValue: (r) => r.earliest_expiry,
    },
    {
      key: 'cold',
      header: t('wf.availability.coldChain'),
      cell: (r) =>
        !medicine?.cold_chain ? (
          <span className="text-xs text-subtle">{t('wf.availability.coldNa')}</span>
        ) : r.cold_chain_ok ? (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-low-fg">
            <Snowflake className="size-3.5" aria-hidden />
            {t('wf.availability.coldOk')}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-high-fg">
            <TriangleAlert className="size-3.5" aria-hidden />
            {t('wf.availability.coldNo')}
          </span>
        ),
      sortValue: (r) => (r.cold_chain_ok ? 1 : 0),
    },
  ]
  if (canCreate)
    columns.push({
      key: 'action',
      header: <span className="sr-only">{t('actions.requestTransfer')}</span>,
      align: 'right',
      cell: (r) => {
        const disabledReason = !nearFacility
          ? t('wf.availability.needNear')
          : r.facility.id === nearId
            ? t('wf.availability.self')
            : null
        if (r.shareable_units <= 0 || !medicine) return null
        const btn = (
          <Button
            size="sm"
            variant="outline"
            disabled={!!disabledReason}
            onClick={() =>
              nearFacility &&
              setRequest({ medicine, from: r.facility, to: nearFacility, maxQty: r.shareable_units })
            }
          >
            <Send className="size-3.5" aria-hidden />
            {t('actions.requestTransfer')}
          </Button>
        )
        return disabledReason ? (
          <Tooltip content={disabledReason}>
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- tooltip trigger: keyboard focus shows why the button is disabled */}
            <span tabIndex={0} className="inline-flex rounded-lg">
              {btn}
            </span>
          </Tooltip>
        ) : (
          btn
        )
      },
    })

  return (
    <div className="mr-stagger">
      <PageHeader title={t('nav.availability')} icon={MapPinned} description={t('wf.availability.description')} />

      <SectionCard title={t('common.search')} icon={Search} className="mb-4" bodyClassName="space-y-3">
        <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <div>
            <Label htmlFor="avail-search">{t('common.search')}</Label>
            <Input
              id="avail-search"
              type="search"
              value={search}
              placeholder={t('wf.availability.searchPlaceholder')}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && filteredMeds.length > 0) setParam('medicine', String(filteredMeds[0].id))
              }}
            />
          </div>
          <div>
            <Label htmlFor="avail-medicine">{t('wf.availability.medicine')}</Label>
            <Select
              id="avail-medicine"
              value={medicineId ?? ''}
              disabled={meds.isLoading}
              onChange={(e) => setParam('medicine', e.target.value || undefined)}
              placeholder={t('wf.availability.pickMedicine')}
              options={[
                ...(medicine && !filteredMeds.includes(medicine) ? [medicine] : []),
                ...filteredMeds,
              ].map((m) => ({ value: m.id, label: medLabel(m) }))}
            />
          </div>
          <div>
            <Label htmlFor="avail-near">{t('wf.availability.near')}</Label>
            <Select
              id="avail-near"
              value={nearId ?? 'none'}
              disabled={facilities.isLoading}
              onChange={(e) => setParam('near', e.target.value)}
            >
              <option value="none">{t('wf.availability.nearAny')}</option>
              {(facilities.data ?? []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.label ? `${f.label} · ${f.name}` : f.name}
                </option>
              ))}
            </Select>
          </div>
        </div>
        {labelled.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {labelled.map((m) => (
              <Button
                key={m.id}
                size="sm"
                variant={m.id === medicineId ? 'secondary' : 'ghost'}
                aria-pressed={m.id === medicineId}
                onClick={() => setParam('medicine', String(m.id))}
              >
                <MedicineName medicine={m} />
              </Button>
            ))}
          </div>
        )}
      </SectionCard>

      <SectionCard
        title={t('wf.availability.results')}
        icon={PackageSearch}
        description={
          medicine
            ? `${medLabel(medicine)}${nearFacility ? ` · ${t('wf.availability.near')} ${nearFacility.name}` : ''}${
                avail.data ? ` · ${t('wf.availability.resultsCount', { count: avail.data.length })}` : ''
              }`
            : undefined
        }
        bodyClassName="p-0"
      >
        {medicineId === undefined ? (
          <EmptyState icon={Search} title={t('wf.availability.startTitle')} description={t('wf.availability.startHint')} />
        ) : (
          <DataTable
            columns={columns}
            rows={avail.data}
            rowKey={(r) => r.facility.id}
            selectedKey={request?.from.id}
            loading={avail.isLoading || avail.isPlaceholderData}
            error={avail.error}
            onRetry={() => avail.refetch()}
            initialSort={{ key: 'time', dir: 'asc' }}
            caption={t('wf.availability.results')}
            empty={
              <EmptyState
                icon={PackageSearch}
                title={t('wf.availability.emptyTitle')}
                description={t('wf.availability.emptyHint')}
              />
            }
          />
        )}
      </SectionCard>

      <RequestTransferDialog request={request} onClose={() => setRequest(null)} />
    </div>
  )
}
