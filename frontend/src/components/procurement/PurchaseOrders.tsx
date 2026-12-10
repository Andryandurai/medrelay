// Purchase orders: PoPdfButtons (download + preview), PoDialog (the PO just created, with its lines) and
// PurchaseOrderList (GET /procurement/pos as a sortable table; selectedId? marks the PO whose dialog is open).
// Line quantities use plural unit labels ('500 capsules').
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Eye, FileDown, FileText } from 'lucide-react'
import { downloadPurchaseOrderPdf, previewPurchaseOrderPdf, usePurchaseOrders } from '@/api/hooks'
import type { PurchaseOrderOut } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { FacilityName, MedicineName } from '@/components/EntityName'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { formatDate, formatINR, formatQty } from '@/lib/format'
import '@/components/studio/i18n'

export function PoPdfButtons({ po, compact }: { po: PurchaseOrderOut; compact?: boolean }) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState<'download' | 'preview' | null>(null)
  const run = async (kind: 'download' | 'preview') => {
    setBusy(kind)
    try {
      if (kind === 'download') await downloadPurchaseOrderPdf(po.id, po.pdf_url)
      else await previewPurchaseOrderPdf(po.id, po.pdf_url)
    } catch (e) {
      toast.error(e)
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className="inline-flex flex-wrap gap-1.5">
      <Button
        size={compact ? 'sm' : 'md'}
        variant={compact ? 'ghost' : 'primary'}
        onClick={() => run('download')}
        loading={busy === 'download'}
        aria-label={`${t('wf.procurement.downloadPdf')} ${po.po_number}`}
      >
        <FileDown className="size-4" aria-hidden />
        {compact ? 'PDF' : t('wf.procurement.downloadPdf')}
      </Button>
      <Button
        size={compact ? 'sm' : 'md'}
        variant={compact ? 'ghost' : 'outline'}
        onClick={() => run('preview')}
        loading={busy === 'preview'}
        aria-label={`${t('wf.procurement.previewPdf')} ${po.po_number}`}
      >
        <Eye className="size-4" aria-hidden />
        {compact ? null : t('wf.procurement.previewPdf')}
      </Button>
    </div>
  )
}

export function PoDialog({ po, onClose }: { po: PurchaseOrderOut | null; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  if (!po) return null
  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t('wf.procurement.poTitle', { number: po.po_number })}
      description={`${formatDate(po.created_sim_date, i18n.language)}${po.created_by_name ? ` · ${po.created_by_name}` : ''} · ${t('common.simulation')}`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
          <PoPdfButtons po={po} />
        </>
      }
    >
      <div className="animate-fade-in space-y-3">
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
          <span>
            {t('wf.procurement.poTotal')}: <strong className="tabular-nums">{formatINR(po.total_inr)}</strong>
          </span>
          <span className="text-muted">
            {t('wf.procurement.budget')}: <span className="tabular-nums">{formatINR(po.budget_inr)}</span>
          </span>
          <Badge tone="brand">{po.status}</Badge>
        </div>
        <div className="relative overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-sm">
            <caption className="sr-only">{t('wf.procurement.poLines')}</caption>
            <thead className="bg-surface-2/70 text-xs text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('wf.procurement.medicine')}
                </th>
                <th scope="col" className="px-3 py-2 text-left font-semibold">
                  {t('wf.procurement.facility')}
                </th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">
                  {t('wf.procurement.qty')}
                </th>
                <th scope="col" className="px-3 py-2 text-right font-semibold">
                  {t('wf.procurement.value')}
                </th>
              </tr>
            </thead>
            <tbody>
              {po.lines.map((l, i) => (
                <tr key={`${l.facility.id}-${l.medicine.id}-${i}`} className="border-t border-line">
                  <td className="px-3 py-2">
                    <MedicineName medicine={l.medicine} />
                  </td>
                  <td className="px-3 py-2">
                    <FacilityName facility={l.facility} link={false} />
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatQty(l.qty, l.medicine.unit)}{' '}
                    <span className="text-xs text-muted">({t('wf.studio.packs', { count: l.packs })})</span>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{formatINR(l.value_inr)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Dialog>
  )
}

export function PurchaseOrderList({
  onOpen,
  selectedId,
}: {
  onOpen: (po: PurchaseOrderOut) => void
  selectedId?: number
}) {
  const { t, i18n } = useTranslation()
  const pos = usePurchaseOrders()
  const columns: Column<PurchaseOrderOut>[] = [
    {
      key: 'number',
      header: t('wf.procurement.poNumber'),
      cell: (po) => <span className="font-semibold">{po.po_number}</span>,
      sortValue: (po) => po.po_number,
    },
    {
      key: 'created',
      header: t('wf.procurement.created'),
      cell: (po) => formatDate(po.created_sim_date, i18n.language),
      sortValue: (po) => po.created_sim_date,
    },
    { key: 'by', header: t('wf.procurement.createdBy'), cell: (po) => po.created_by_name ?? '—' },
    {
      key: 'lines',
      header: t('wf.procurement.poLines'),
      align: 'right',
      cell: (po) => t('wf.procurement.lines', { count: po.lines.length }),
      sortValue: (po) => po.lines.length,
    },
    {
      key: 'total',
      header: t('wf.procurement.poTotal'),
      align: 'right',
      cell: (po) => <span className="tabular-nums">{formatINR(po.total_inr)}</span>,
      sortValue: (po) => po.total_inr,
    },
    { key: 'status', header: t('wf.procurement.status'), cell: (po) => <Badge tone="neutral">{po.status}</Badge> },
    {
      key: 'pdf',
      header: <span className="sr-only">PDF</span>,
      align: 'right',
      cell: (po) => (
        // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- only stops row activation; the PDF buttons inside are the controls
        <span onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
          <PoPdfButtons po={po} compact />
        </span>
      ),
    },
  ]
  return (
    <DataTable
      columns={columns}
      rows={pos.data}
      rowKey={(po) => po.id}
      loading={pos.isLoading}
      error={pos.error}
      onRetry={() => pos.refetch()}
      onRowClick={onOpen}
      selectedKey={selectedId}
      initialSort={{ key: 'created', dir: 'desc' }}
      caption={t('wf.procurement.pos')}
      empty={
        <EmptyState
          compact
          icon={FileText}
          title={t('wf.procurement.posEmpty')}
          description={t('wf.procurement.posEmptyHint')}
        />
      }
    />
  )
}
