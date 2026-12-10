// Scenario0Card (Command Centre): the challenge's own table (Facilities A, B, C x Medicines X, Y, Z),
// live from the API, plus the engines' response (transfers proposed between labelled facilities).
// Data: GET /facilities and /medicines for the labels, GET /inventory?facility_id= per labelled facility (same query
// keys as useInventory, so D3's ChangeDigest shares the cache) and GET /proposals?status=<PROPOSAL_TRAIL> (the same
// filter as the guided demo). Every number is an API value: on_hand, rounded days_of_cover, risk_level.
// Renders only for NETWORK users when sim.scenario0_loaded and at least one labelled facility and medicine exist.
// The grid uses ARIA table roles on divs (not a <table> element): E2E reads the Top risks table as the page's first
// <table>, so this card must not add one above it. Each cell links to /medicine/:f/:m.
// Exports: Scenario0Card, useScenario0Visible() (for the page header's jump link).
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useQueries } from '@tanstack/react-query'
import { ArrowRight, Grid3x3, RotateCcw, Workflow } from 'lucide-react'
import { qk, useFacilities, useMedicines, useProposals, useSimState } from '@/api/hooks'
import { api } from '@/api/client'
import type { FacilitySummary, InventoryRow, Medicine, Proposal } from '@/api/types'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { StatusBadge } from '@/components/studio/shared'
import { Skeleton } from '@/components/ui/skeleton'
import { formatNumber, unitLabel } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useAuth } from '@/stores/auth'
import './strings'

/** Same status filter as the guided demo (components/tour/steps.ts), so the cache is shared. */
const TRAIL_FILTER = { status: 'PROPOSED,APPROVED,DISPATCHED,IN_TRANSIT,RECEIVED' }
const STATUS_ORDER: Record<string, number> = { PROPOSED: 0, APPROVED: 1, DISPATCHED: 2, IN_TRANSIT: 3, RECEIVED: 4 }

const byLabel = <T extends { label: string | null }>(a: T, b: T) => String(a.label).localeCompare(String(b.label))

/** Labelled facilities and medicines, and whether the card should render for the current user. */
export function useScenario0Visible(): { show: boolean; facilities: FacilitySummary[]; medicines: Medicine[] } {
  const user = useAuth((s) => s.user)
  const network = user?.scope === 'NETWORK'
  const sim = useSimState()
  const fq = useFacilities({ enabled: network })
  const mq = useMedicines({ enabled: network })
  const facilities = (fq.data ?? []).filter((f) => f.label).sort(byLabel)
  const medicines = (mq.data ?? []).filter((m) => m.label).sort(byLabel)
  const show = network && !!sim.data?.scenario0_loaded && facilities.length > 0 && medicines.length > 0
  return { show, facilities, medicines }
}

function Badge({ label, kind }: { label: string; kind: 'facility' | 'medicine' }) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-5 shrink-0 items-center justify-center rounded text-[11px] font-bold',
        kind === 'facility' ? 'bg-brand text-brand-fg' : 'bg-ink text-canvas',
      )}
    >
      {label}
    </span>
  )
}

function Cell({ f, m, row, index }: { f: FacilitySummary; m: Medicine; row: InventoryRow | undefined; index: number }) {
  const { t } = useTranslation()
  const level = row?.risk_level
  const urgent = level === 'CRITICAL' || level === 'HIGH'
  return (
    <div role="cell" className="min-w-0 animate-fade-in" style={{ animationDelay: `${index * 30}ms` }}>
      <Link
        to={`/medicine/${f.id}/${m.id}`}
        className="flex min-h-16 min-w-24 flex-col justify-center gap-1 rounded-lg border border-transparent p-2 transition-colors duration-150 hover:border-line hover:bg-surface-2"
      >
        <span className="sr-only">
          {t('command.s0.cell', { facility: `Facility ${f.label}`, medicine: `Medicine ${m.label}` })}:{' '}
        </span>
        {row ? (
          <>
            <span className="flex min-w-0 items-baseline gap-1">
              <span className="text-metric-sm tabular-nums">{formatNumber(row.on_hand)}</span>
              <span className="truncate text-xs text-muted">{unitLabel(m.unit, row.on_hand)}</span>
            </span>
            {urgent ? (
              <RiskChip level={level} size="sm" className="self-start" />
            ) : (
              <span className="text-xs text-subtle">
                {row.days_of_cover === null
                  ? '—'
                  : t('command.s0.cover', { d: formatNumber(Math.round(row.days_of_cover)) })}
              </span>
            )}
          </>
        ) : (
          <span className="text-sm text-subtle">
            <span aria-hidden>—</span>
            <span className="sr-only">{t('command.s0.noData')}</span>
          </span>
        )}
      </Link>
    </div>
  )
}

function ResponseItem({ p }: { p: Proposal }) {
  const { t } = useTranslation()
  const med = p.medicine.label ?? p.medicine.name
  return (
    <li>
      <Link
        to={`/redistribution?proposal=${p.id}&status=all`}
        className="group flex min-h-11 items-center justify-between gap-3 rounded-lg border border-line px-3 py-2 transition-colors duration-150 hover:border-line-strong hover:bg-surface-2"
      >
        <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-sm">
          <span className="font-semibold">
            {p.from_facility.label} → {p.to_facility.label}
          </span>
          <span className="sr-only">
            ({t('forecast.fromTo', { from: p.from_facility.name, to: p.to_facility.name })})
          </span>
          <span className="text-subtle" aria-hidden>
            ·
          </span>
          {p.medicine.label ? <Badge label={p.medicine.label} kind="medicine" /> : null}
          <span className={p.medicine.label ? 'sr-only' : undefined}>{p.medicine.label ? `Medicine ${med}` : med}</span>
          <span className="text-subtle" aria-hidden>
            ·
          </span>
          <span className="tabular-nums">
            {formatNumber(p.qty)} {unitLabel(p.medicine.unit, p.qty)}
          </span>
        </span>
        <span className="flex shrink-0 items-center gap-1.5">
          <StatusBadge status={p.status} />
          <ArrowRight
            className="size-4 text-subtle transition-transform duration-150 group-hover:translate-x-0.5"
            aria-hidden
          />
        </span>
      </Link>
    </li>
  )
}

export function Scenario0Card({ className }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const capId = useId()
  const { show, facilities, medicines } = useScenario0Visible()
  const invs = useQueries({
    queries: facilities.map((f) => ({
      queryKey: qk.inventory({ facility_id: f.id }),
      queryFn: () => api.get<InventoryRow[]>('/inventory', { facility_id: f.id }),
      enabled: show,
    })),
  })
  const pq = useProposals(TRAIL_FILTER, { enabled: show })
  if (!show) return null

  const rowFor = (fi: number, m: Medicine) => invs[fi]?.data?.find((r) => r.medicine.id === m.id)
  const loadingInv = invs.some((q) => q.isLoading)
  const labelled = (pq.data ?? [])
    .filter((p) => p.from_facility.label && p.to_facility.label)
    .sort(
      (a, b) =>
        (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) ||
        String(a.to_facility.label).localeCompare(String(b.to_facility.label)) ||
        a.id - b.id,
    )
  const played = labelled.some((p) => p.status !== 'PROPOSED')
  const cols = { gridTemplateColumns: `minmax(7rem,1.1fr) repeat(${facilities.length}, minmax(6rem,1fr))` }

  return (
    <SectionCard
      id="scenario0"
      tourId="scenario0"
      title={t('command.s0.title')}
      icon={Grid3x3}
      description={t('command.s0.desc')}
      className={cn('scroll-mt-28', className)}
    >
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div role="table" aria-labelledby={capId} className="min-w-0 overflow-x-auto">
          <div id={capId} className="sr-only">
            {t('command.s0.caption')}
          </div>
          <div role="rowgroup">
            <div role="row" className="grid gap-1.5 border-b border-line pb-2" style={cols}>
              <div role="columnheader" className="self-end px-2 text-xs font-semibold text-muted">
                <span className="sr-only">{t('command.col.medicine')}</span>
              </div>
              {facilities.map((f) => (
                <div role="columnheader" key={f.id} className="min-w-0 px-2" title={f.name}>
                  <span className="flex items-start gap-1.5">
                    <Badge label={String(f.label)} kind="facility" />
                    <span className="sr-only">{`Facility ${f.label}: ${f.name}, `}</span>
                    <span className="line-clamp-2 min-w-0 pt-0.5 text-xs leading-4 font-semibold text-ink">
                      {t(`command.facilityType.${f.type}`, { defaultValue: f.type })}
                    </span>
                  </span>
                  <span aria-hidden className="mt-0.5 block truncate text-[11px] text-subtle">
                    {f.name}
                  </span>
                </div>
              ))}
            </div>
          </div>
          <div role="rowgroup" className="divide-y divide-line">
            {medicines.map((m, ri) => (
              <div role="row" key={m.id} className="grid items-center gap-1.5 py-1" style={cols}>
                <div role="rowheader" className="flex min-w-0 items-center gap-1.5 px-2" title={m.display_name}>
                  <Badge label={String(m.label)} kind="medicine" />
                  <span className="sr-only">{`Medicine ${m.label}: `}</span>
                  <span
                    lang={i18n.language === 'ta' ? 'en' : undefined}
                    className="min-w-0 text-sm leading-5 font-medium"
                  >
                    {m.generic_name || m.name}
                  </span>
                </div>
                {facilities.map((f, ci) =>
                  loadingInv && !invs[ci]?.data ? (
                    <div role="cell" key={f.id} className="p-2">
                      <Skeleton className="h-12 w-full rounded-lg" />
                    </div>
                  ) : (
                    <Cell key={f.id} f={f} m={m} row={rowFor(ci, m)} index={ri * facilities.length + ci} />
                  ),
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Workflow className="size-4 text-brand" aria-hidden />
            {t('command.s0.response')}
          </h3>
          <p className="mt-0.5 text-xs text-muted">{t('command.s0.responseDesc')}</p>
          {pq.isLoading ? (
            <div className="mt-3 space-y-2" aria-hidden>
              <Skeleton className="h-11 w-full rounded-lg" />
              <Skeleton className="h-11 w-full rounded-lg" />
            </div>
          ) : labelled.length === 0 ? (
            <p className="mt-3 rounded-lg border border-dashed border-line-strong px-3 py-3 text-sm text-muted">
              {t('command.s0.empty')}
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {labelled.slice(0, 6).map((p) => (
                <ResponseItem key={p.id} p={p} />
              ))}
            </ul>
          )}
          {played && (
            <p className="mt-3 flex items-center gap-1.5 text-xs text-muted">
              <RotateCcw className="size-3.5 shrink-0 text-subtle" aria-hidden />
              {t('command.s0.played')}
            </p>
          )}
        </div>
      </div>
    </SectionCard>
  )
}
