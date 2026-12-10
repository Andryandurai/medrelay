// BatchesTable: batches on hand with the FEFO projection (ForecastOut.batches).
// Props: batches (ForecastBatch[]), unit? (medicine unit), loading?, className.
// Columns: lot, expiry date, days to expiry, on hand, expected used before expiry, units at risk, action.
import { useTranslation } from 'react-i18next'
import { ArrowRightLeft, CircleCheck, Clock, Trash2, Undo2, type LucideIcon } from 'lucide-react'
import type { ExpiryAction, ForecastBatch } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { Badge, type BadgeTone } from '@/components/ui/badge'
import { EmptyState } from '@/components/ui/states'
import { formatDate, formatNumber } from '@/lib/format'

const actionIcon: Record<ExpiryAction, LucideIcon> = {
  NONE: CircleCheck,
  USE_FIRST: Clock,
  TRANSFER: ArrowRightLeft,
  RETURN: Undo2,
  WRITE_OFF: Trash2,
}
const actionTone: Record<ExpiryAction, BadgeTone> = {
  NONE: 'neutral',
  USE_FIRST: 'brand',
  TRANSFER: 'brand',
  RETURN: 'outline',
  WRITE_OFF: 'outline',
}

export function ExpiryActionBadge({ action }: { action: ExpiryAction | string | null | undefined }) {
  const { t } = useTranslation()
  // The API may send null when the FEFO projection has nothing to say about a batch.
  if (!action) return <span className="text-subtle">—</span>
  const a = (action in actionIcon ? action : 'NONE') as ExpiryAction
  const Icon = actionIcon[a]
  return (
    <Badge tone={actionTone[a]}>
      <Icon className="size-3.5" aria-hidden />
      {t(`forecast.action.${a}`)}
    </Badge>
  )
}

export function BatchesTable({
  batches,
  loading,
  className,
}: {
  batches: ForecastBatch[] | undefined
  loading?: boolean
  className?: string
}) {
  const { t, i18n } = useTranslation()
  const cols: Column<ForecastBatch>[] = [
    {
      key: 'lot',
      header: t('forecast.col.lot'),
      cell: (b) => <span className="font-mono text-xs whitespace-nowrap">{b.lot_no}</span>,
    },
    {
      key: 'expiry',
      header: t('forecast.col.expiry'),
      cell: (b) => <span className="tabular-nums whitespace-nowrap">{formatDate(b.expiry_date, i18n.language)}</span>,
      sortValue: (b) => b.expiry_date,
    },
    {
      key: 'dte',
      header: t('forecast.col.daysToExpiry'),
      align: 'right',
      cell: (b) => <span className="tabular-nums">{formatNumber(b.days_to_expiry)}</span>,
      sortValue: (b) => b.days_to_expiry,
    },
    {
      key: 'qty',
      header: t('forecast.col.qty'),
      align: 'right',
      cell: (b) => <span className="tabular-nums">{formatNumber(b.qty_on_hand)}</span>,
      sortValue: (b) => b.qty_on_hand,
    },
    {
      key: 'used',
      header: t('forecast.col.consumed'),
      align: 'right',
      cell: (b) => <span className="tabular-nums">{formatNumber(b.expected_consumed_before_expiry)}</span>,
      sortValue: (b) => b.expected_consumed_before_expiry,
    },
    {
      key: 'risk',
      header: t('forecast.col.atRisk'),
      align: 'right',
      cell: (b) => (
        <span
          className={(b.units_at_risk ?? 0) > 0 ? 'font-semibold text-high-fg tabular-nums' : 'text-muted tabular-nums'}
        >
          {formatNumber(b.units_at_risk)}
        </span>
      ),
      sortValue: (b) => b.units_at_risk,
    },
    { key: 'action', header: t('forecast.col.action'), cell: (b) => <ExpiryActionBadge action={b.action} /> },
  ]
  return (
    <DataTable
      className={className}
      columns={cols}
      rows={batches}
      rowKey={(b) => b.id}
      loading={loading}
      dense
      caption={t('forecast.batchesTitle')}
      initialSort={{ key: 'expiry', dir: 'asc' }}
      empty={<EmptyState compact title={t('forecast.batchesEmpty')} />}
    />
  )
}
