// File downloads and previews: transfer notes, purchase-order PDFs, audit receipts, and upload templates.
import { useMutation } from '@tanstack/react-query'
import { downloadFile, openFileInNewTab } from '../client'
import type { AuditCheckpointOut, AuditReceipt, UploadKind } from '../types'

/** Saves the transfer note PDF (GET /transfers/{id}/note.pdf). */
export function downloadTransferNote(id: number) {
  return downloadFile(`/transfers/${id}/note.pdf`, `MedRelay-transfer-${id}.pdf`)
}

export const useDownloadTransferNote = () => useMutation({ mutationFn: (id: number) => downloadTransferNote(id) })

/** Saves a PO PDF. Pass the PO id (and optionally its pdf_url). */
export function downloadPurchaseOrderPdf(id: number, pdfUrl?: string) {
  return downloadFile(pdfUrl || `/procurement/po/${id}.pdf`, `MedRelay-PO-${id}.pdf`)
}

/** Opens a PO PDF in a new tab (preview). */
export function previewPurchaseOrderPdf(id: number, pdfUrl?: string) {
  return openFileInNewTab(pdfUrl || `/procurement/po/${id}.pdf`)
}

export const useDownloadPurchaseOrderPdf = () =>
  useMutation({ mutationFn: ({ id, pdfUrl }: { id: number; pdfUrl?: string }) => downloadPurchaseOrderPdf(id, pdfUrl) })

/** Saves a checkpoint receipt as JSON (head_id, head_hash, mac, algorithm). */
export function downloadReceipt(receipt: AuditCheckpointOut | AuditReceipt) {
  const blob = new Blob([JSON.stringify(receipt, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = `medrelay-audit-receipt-${receipt.head_id}.json`
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }
}

/** Saves GET /uploads/templates/{kind} (header + 2 rows from current data; validates with 0 errors). */
export function downloadUploadTemplate(kind: UploadKind) {
  return downloadFile(`/uploads/templates/${kind}`, `medrelay-${kind}-template.csv`)
}

export const useDownloadUploadTemplate = () =>
  useMutation({ mutationFn: (kind: UploadKind) => downloadUploadTemplate(kind) })
