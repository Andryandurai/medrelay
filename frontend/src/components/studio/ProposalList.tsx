// ProposalList: left pane of the Redistribution Studio. Filters (medicine / status group / urgency) and a
// selectable list of proposals (priority = the engine's proposal score, INR waste avoided, receiver RiskChip, admin
// badge). 'Priority 4,266' (whole number; hover shows how it is ranked, the Studio header has the same
// hint for keyboard and screen-reader users), plural quantities ('16 capsules').
// Props: proposals (Proposal[] | undefined), loading, error, onRetry, selectedId, onSelect(id),
// medicineId / onMedicineChange, statusGroup / onStatusGroupChange, urgency / onUrgencyChange.
import { useTranslation } from 'react-i18next'
import { ArrowLeftRight, ShieldAlert } from 'lucide-react'
import { useMedicines } from '@/api/hooks'
import { LEVELS, type Level, type Proposal } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { RiskChip } from '@/components/RiskChip'
import { Badge } from '@/components/ui/badge'
import { Label } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { formatINR, formatNumber, formatQty } from '@/lib/format'
import { cn } from '@/lib/utils'
import { RouteLine, STATUS_GROUPS, StatusBadge, type StatusGroupKey } from './shared'

export function ProposalFilters({
  medicineId,
  onMedicineChange,
  statusGroup,
  onStatusGroupChange,
  urgency,
  onUrgencyChange,
}: {
  medicineId: number | undefined
  onMedicineChange: (id: number | undefined) => void
  statusGroup: StatusGroupKey
  onStatusGroupChange: (g: StatusGroupKey) => void
  urgency: Level | ''
  onUrgencyChange: (l: Level | '') => void
}) {
  const { t } = useTranslation()
  const meds = useMedicines()
  const medOptions = (meds.data ?? [])
    .slice()
    .sort((a, b) => (a.label ?? 'zz').localeCompare(b.label ?? 'zz') || a.name.localeCompare(b.name))
    .map((m) => ({
      value: m.id,
      label: m.label ? `${m.label} · ${m.display_name || m.name}` : m.display_name || m.name,
    }))
  return (
    <div
      className="grid grid-cols-1 gap-2 sm:grid-cols-3 lg:grid-cols-1"
      role="group"
      aria-label={t('wf.studio.filters')}
    >
      <div>
        <Label htmlFor="studio-status" className="mb-1 text-xs text-muted">
          {t('wf.studio.status')}
        </Label>
        <Select
          id="studio-status"
          value={statusGroup}
          onChange={(e) => onStatusGroupChange(e.target.value as StatusGroupKey)}
          options={STATUS_GROUPS.map((g) => ({ value: g.key, label: t(g.labelKey) }))}
        />
      </div>
      <div>
        <Label htmlFor="studio-medicine" className="mb-1 text-xs text-muted">
          {t('wf.studio.medicine')}
        </Label>
        <Select
          id="studio-medicine"
          value={medicineId ?? ''}
          onChange={(e) => onMedicineChange(e.target.value ? Number(e.target.value) : undefined)}
          placeholder={t('wf.studio.allMedicines')}
          options={medOptions}
        />
      </div>
      <div>
        <Label htmlFor="studio-urgency" className="mb-1 text-xs text-muted">
          {t('wf.studio.urgency')}
        </Label>
        <Select
          id="studio-urgency"
          value={urgency}
          onChange={(e) => onUrgencyChange(e.target.value as Level | '')}
          placeholder={t('wf.studio.anyUrgency')}
          options={LEVELS.map((l) => ({ value: l, label: t(`risk.${l}`) }))}
        />
      </div>
    </div>
  )
}

export function ProposalList({
  proposals,
  loading,
  error,
  onRetry,
  selectedId,
  onSelect,
}: {
  proposals: Proposal[] | undefined
  loading?: boolean
  error?: unknown
  onRetry?: () => void
  selectedId: number | undefined
  onSelect: (id: number) => void
}) {
  const { t } = useTranslation()
  if (error) return <ErrorState error={error} onRetry={onRetry} compact />
  if (loading && !proposals)
    return (
      <div className="space-y-2" aria-busy="true">
        <span className="sr-only">{t('common.loading')}</span>
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className="h-24 w-full rounded-lg" />
        ))}
      </div>
    )
  if (!proposals?.length)
    return (
      <EmptyState
        compact
        icon={ArrowLeftRight}
        title={t('wf.studio.emptyTitle')}
        description={t('wf.studio.emptyHint')}
      />
    )
  return (
    <ul className="space-y-2" aria-label={t('wf.studio.list')}>
      {proposals.map((p) => {
        const active = p.id === selectedId
        return (
          <li key={p.id}>
            <button
              type="button"
              aria-current={active ? 'true' : undefined}
              onClick={() => onSelect(p.id)}
              className={cn(
                'w-full rounded-lg border px-3 py-2.5 text-left transition-colors duration-150 ease-out',
                active
                  ? 'border-brand bg-brand-soft/60 ring-1 ring-brand'
                  : 'border-line bg-surface hover:border-line-strong hover:bg-surface-2/60',
              )}
            >
              <div className="flex items-start justify-between gap-2">
                <MedicineName medicine={p.medicine} className="text-sm font-semibold" />
                <RiskChip level={p.receiver_level} size="sm" />
              </div>
              <div className="mt-1 text-xs text-muted">
                <RouteLine from={p.from_facility} to={p.to_facility} />
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                <span className="font-semibold tabular-nums">{formatQty(p.qty, p.medicine.unit)}</span>
                <span className="text-muted" title={t('wf.studio.priorityHint')}>
                  {t('wf.studio.priority')}{' '}
                  <span className="font-semibold text-ink tabular-nums">{formatNumber(p.score, 0)}</span>
                </span>
                {p.waste_avoided_inr > 0 && (
                  <span className="text-muted">
                    <span className="font-semibold text-ink tabular-nums">
                      {formatINR(p.waste_avoided_inr, { compact: true })}
                    </span>{' '}
                    {t('wf.studio.wasteAvoided')}
                  </span>
                )}
              </div>
              {(p.status !== 'PROPOSED' || p.requires_admin) && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {p.status !== 'PROPOSED' && <StatusBadge status={p.status} />}
                  {p.requires_admin && p.status === 'PROPOSED' && (
                    <Badge tone="outline">
                      <ShieldAlert className="size-3" aria-hidden />
                      {t('wf.studio.adminBadge')}
                    </Badge>
                  )}
                </div>
              )}
            </button>
          </li>
        )
      })}
    </ul>
  )
}
