// SuggestionTable: procurement suggestions, sortable, optionally grouped by VED or ABC, with RiskChip,
// a "transfers already cover N units" hint and row selection for "Create PO" (only when `selectable`).
// Props: items (ProcurementItem[] | undefined), loading, error, onRetry, groupBy ('none'|'ved'|'abc'),
// selectable, selected (Set<number>), onToggle(id), onRowClick?(item), selectedId? (the row whose Why drawer is
// open: teal left edge via DataTable selectedKey). Quantities use plural unit labels ('500 capsules').
import { useTranslation } from 'react-i18next'
import { ShoppingCart, Truck } from 'lucide-react'
import type { ProcurementItem } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { levelRank, RiskChip } from '@/components/RiskChip'
import { Badge } from '@/components/ui/badge'
import { EmptyState } from '@/components/ui/states'
import { formatINR, formatNumber, unitLabel } from '@/lib/format'
import '@/components/studio/i18n'

export type GroupBy = 'none' | 'ved' | 'abc'

const VED_ORDER = ['V', 'E', 'D']
const ABC_ORDER = ['A', 'B', 'C']

export function groupItems(items: ProcurementItem[], groupBy: GroupBy): { key: string; items: ProcurementItem[] }[] {
  if (groupBy === 'none') return [{ key: 'all', items }]
  const keyOf = (i: ProcurementItem) => (groupBy === 'ved' ? i.medicine.ved_class : i.abc_class) || '?'
  const order = groupBy === 'ved' ? VED_ORDER : ABC_ORDER
  const map = new Map<string, ProcurementItem[]>()
  for (const it of items) {
    const k = keyOf(it)
    map.set(k, [...(map.get(k) ?? []), it])
  }
  return [...map.entries()]
    .sort(([a], [b]) => {
      const ia = order.indexOf(a)
      const ib = order.indexOf(b)
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b)
    })
    .map(([key, items]) => ({ key, items }))
}

export function SuggestionTable({
  items,
  loading,
  error,
  onRetry,
  groupBy,
  selectable,
  selected,
  onToggle,
  onRowClick,
  selectedId,
}: {
  items: ProcurementItem[] | undefined
  loading?: boolean
  error?: unknown
  onRetry?: () => void
  groupBy: GroupBy
  selectable: boolean
  selected: Set<number>
  onToggle: (id: number) => void
  onRowClick?: (item: ProcurementItem) => void
  selectedId?: number
}) {
  const { t } = useTranslation()

  const columns: Column<ProcurementItem>[] = []
  if (selectable)
    columns.push({
      key: 'select',
      header: <span className="sr-only">{t('common.confirm')}</span>,
      className: 'w-12',
      cell: (r) =>
        r.status === 'IN_PO' ? null : (
          // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- only stops the row click; the checkbox inside is the control
          <label
            className="-m-2 inline-flex size-11 cursor-pointer items-center justify-center"
            onClick={(e) => e.stopPropagation()}
          >
            <input
              type="checkbox"
              className="size-4.5 cursor-pointer accent-[var(--mr-brand)]"
              checked={selected.has(r.id)}
              onChange={() => onToggle(r.id)}
              aria-label={t('wf.procurement.select', {
                name: `${r.medicine.display_name || r.medicine.name} · ${r.facility.name}`,
              })}
            />
          </label>
        ),
    })
  columns.push(
    {
      key: 'medicine',
      header: t('wf.procurement.medicine'),
      cell: (r) => <MedicineName medicine={r.medicine} facilityId={r.facility.id} />,
      sortValue: (r) => r.medicine.display_name || r.medicine.name,
    },
    {
      key: 'facility',
      header: t('wf.procurement.facility'),
      cell: (r) => <FacilityName facility={r.facility} />,
      sortValue: (r) => r.facility.name,
    },
    {
      key: 'ved',
      header: t('wf.procurement.ved'),
      align: 'center',
      cell: (r) => (
        <Badge
          tone="outline"
          title={t(`wf.procurement.vedName.${r.medicine.ved_class}`, { defaultValue: r.medicine.ved_class })}
        >
          {r.medicine.ved_class}
        </Badge>
      ),
      sortValue: (r) => VED_ORDER.indexOf(r.medicine.ved_class),
    },
    {
      key: 'abc',
      header: t('wf.procurement.abc'),
      align: 'center',
      cell: (r) => <Badge tone="outline">{r.abc_class || '—'}</Badge>,
      sortValue: (r) => r.abc_class,
    },
    {
      key: 'risk',
      header: t('wf.procurement.risk'),
      cell: (r) => <RiskChip level={r.risk_level} size="sm" />,
      sortValue: (r) => levelRank(r.risk_level),
    },
    {
      key: 'qty',
      header: t('wf.procurement.qty'),
      align: 'right',
      cell: (r) => (
        <div className="space-y-0.5">
          <div className="font-semibold tabular-nums">
            {formatNumber(r.qty)}{' '}
            <span className="text-xs font-normal text-muted">{unitLabel(r.medicine.unit, r.qty)}</span>
          </div>
          <div className="text-xs text-muted tabular-nums">{t('wf.studio.packs', { count: r.packs })}</div>
          {r.transfer_covered_qty > 0 && (
            <div className="inline-flex items-center gap-1 text-xs text-brand-ink">
              <Truck className="size-3.5" aria-hidden />
              {t('wf.procurement.transferCovers', { qty: formatNumber(r.transfer_covered_qty) })}
            </div>
          )}
        </div>
      ),
      sortValue: (r) => r.qty,
    },
    {
      key: 'value',
      header: t('wf.procurement.value'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatINR(r.value_inr)}</span>,
      sortValue: (r) => r.value_inr,
    },
    {
      key: 'priority',
      header: t('wf.procurement.priority'),
      align: 'right',
      cell: (r) => <span className="tabular-nums">{formatNumber(r.priority, 2)}</span>,
      sortValue: (r) => r.priority,
    },
    {
      key: 'budget',
      header: t('wf.procurement.budgetStatus'),
      cell: (r) =>
        r.status === 'IN_PO' ? (
          <Badge tone="brand">{t('wf.procurement.inPo')}</Badge>
        ) : r.budget_ok ? (
          <Badge tone="neutral">{t('wf.procurement.inBudget')}</Badge>
        ) : (
          <Badge tone="outline">{t('wf.procurement.overBudget')}</Badge>
        ),
      sortValue: (r) => (r.status === 'IN_PO' ? 2 : r.budget_ok ? 0 : 1),
    },
  )

  const empty = (
    <EmptyState
      icon={ShoppingCart}
      title={t('wf.procurement.emptyTitle')}
      description={t('wf.procurement.emptyHint')}
    />
  )
  if (!items || error || items.length === 0 || groupBy === 'none')
    return (
      <DataTable
        columns={columns}
        rows={items}
        rowKey={(r) => r.id}
        loading={loading}
        error={error}
        onRetry={onRetry}
        onRowClick={onRowClick}
        selectedKey={selectedId}
        caption={t('wf.procurement.suggestions')}
        rowClassName={(r) => (r.budget_ok || r.status === 'IN_PO' ? undefined : 'bg-surface-2/40')}
        empty={empty}
      />
    )

  return (
    <div className="divide-y divide-line">
      {groupItems(items, groupBy).map((g) => (
        <section key={g.key} aria-label={g.key}>
          <h3 className="bg-surface-2/40 px-3 py-2 text-sm font-semibold">
            {t('wf.procurement.groupHeading', {
              name:
                groupBy === 'ved'
                  ? t(`wf.procurement.vedName.${g.key}`, { defaultValue: g.key })
                  : `${t('wf.procurement.abc')} ${g.key}`,
              count: g.items.length,
            })}
          </h3>
          <DataTable
            columns={columns}
            rows={g.items}
            rowKey={(r) => r.id}
            onRowClick={onRowClick}
            selectedKey={selectedId}
            caption={`${t('wf.procurement.suggestions')}: ${g.key}`}
            rowClassName={(r) => (r.budget_ok || r.status === 'IN_PO' ? undefined : 'bg-surface-2/40')}
          />
        </section>
      ))}
    </div>
  )
}
