// PendingProposals (Command Centre): transfer proposals awaiting approval (GET /proposals?status=PROPOSED).
// Each card: medicine, donor -> receiver, quantity, value, waste avoided, receiver risk, a link to the
// Redistribution Studio and an Approve button only when proposal.allowed_actions includes "approve".
// Props: limit? (default 6), className. Approve errors (409 failed check / 403) are shown in a toast.
// The 'Transfer approved' toast keeps 'Download transfer note' and adds 'Show on map', which scrolls the
// Network Pulse into view, where the grey arc redraws in teal with its caption. Quantities use unitLabel.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, Check, ClipboardCheck, ShieldCheck, TriangleAlert } from 'lucide-react'
import { downloadTransferNote, useApproveProposal, useProposals } from '@/api/hooks'
import type { Proposal } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { Button, buttonClasses } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { formatINR, formatNumber, unitLabel } from '@/lib/format'
import { prefersReducedMotion } from '@/lib/utils'
import './strings'

function ProposalCard({
  p,
  onApprove,
  approving,
}: {
  p: Proposal
  onApprove: (p: Proposal) => void
  approving: boolean
}) {
  const { t } = useTranslation()
  const canApprove = p.allowed_actions.includes('approve')
  return (
    <li className="rounded-lg border border-line p-3">
      <div className="flex items-start justify-between gap-2">
        <MedicineName medicine={p.medicine} className="text-sm font-semibold" />
        {p.receiver_level && <RiskChip level={p.receiver_level} size="sm" />}
      </div>
      <p className="mt-1 flex flex-wrap items-center gap-1 text-sm">
        <span className="font-medium">
          {p.from_facility.label ? `${p.from_facility.label} · ` : ''}
          {p.from_facility.name}
        </span>
        <ArrowRight className="size-3.5 text-subtle" aria-label={t('common.to')} />
        <span className="font-medium">
          {p.to_facility.label ? `${p.to_facility.label} · ` : ''}
          {p.to_facility.name}
        </span>
      </p>
      <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
        <div>
          <dt className="text-subtle">{t('command.col.qty')}</dt>
          <dd className="font-semibold tabular-nums">
            {formatNumber(p.qty)} <span className="font-normal text-muted">{unitLabel(p.medicine.unit, p.qty)}</span>
          </dd>
        </div>
        <div>
          <dt className="text-subtle">{t('command.col.value')}</dt>
          <dd className="font-semibold tabular-nums">{formatINR(p.value_inr)}</dd>
        </div>
        <div>
          <dt className="text-subtle">{t('command.col.wasteAvoided')}</dt>
          <dd className="font-semibold text-low-fg tabular-nums">{formatINR(p.waste_avoided_inr)}</dd>
        </div>
      </dl>
      {(p.requires_admin || !p.all_passed) && (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-muted">
          {p.all_passed ? (
            <ShieldCheck className="size-3.5 text-brand" aria-hidden />
          ) : (
            <TriangleAlert className="size-3.5 text-high-fg" aria-hidden />
          )}
          {p.all_passed ? t('command.requiresAdmin') : t('command.checksFailed')}
        </p>
      )}
      <div className="mt-2 flex flex-wrap items-center justify-end gap-2">
        <Link to={`/redistribution?proposal=${p.id}`} className={buttonClasses('ghost', 'sm')}>
          {t('actions.open')}
          <ArrowRight className="size-4" aria-hidden />
        </Link>
        {canApprove && (
          <Button
            size="sm"
            className="min-h-11"
            loading={approving}
            disabled={!p.all_passed}
            onClick={() => onApprove(p)}
          >
            <Check className="size-4" aria-hidden />
            {t('actions.approve')}
          </Button>
        )}
      </div>
    </li>
  )
}

export function PendingProposals({ limit = 6, className }: { limit?: number; className?: string }) {
  const { t } = useTranslation()
  const q = useProposals({ status: 'PROPOSED' })
  const approve = useApproveProposal()
  const [pendingId, setPendingId] = useState<number | null>(null)
  const rows = [...(q.data ?? [])].sort((a, b) => b.score - a.score)

  const onApprove = (p: Proposal) => {
    setPendingId(p.id)
    approve.mutate(p.id, {
      onSuccess: (out) =>
        toast({
          tone: 'success',
          title: t('command.approved'),
          description: t('command.approvedDesc', {
            qty: formatNumber(out.qty),
            unit: unitLabel(out.medicine.unit, out.qty),
            medicine: out.medicine.name,
            from: out.from_facility.name,
            to: out.to_facility.name,
          }),
          actions: [
            {
              label: t('actions.downloadNote'),
              onClick: () => void downloadTransferNote(out.id).catch((e) => toast.error(e)),
            },
            {
              label: t('command.showOnMap'),
              onClick: () =>
                document
                  .getElementById('network-pulse')
                  ?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' }),
            },
          ],
        }),
      onError: (e) => toast.error(e),
      onSettled: () => setPendingId(null),
    })
  }

  return (
    <SectionCard
      title={t('command.proposalsTitle')}
      icon={ClipboardCheck}
      description={t('command.proposalsDesc')}
      className={className}
      actions={
        <Link to="/redistribution" className="text-sm font-medium text-brand-ink hover:underline">
          {t('command.openStudio')}
        </Link>
      }
    >
      {q.isLoading ? (
        <div className="space-y-3" aria-busy="true">
          <span className="sr-only">{t('common.loading')}</span>
          <Skeleton className="h-28 w-full" />
          <Skeleton className="h-28 w-full" />
        </div>
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState compact icon={ClipboardCheck} title={t('command.proposalsEmpty')} />
      ) : (
        <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {rows.slice(0, limit).map((p) => (
            <ProposalCard key={p.id} p={p} onApprove={onApprove} approving={pendingId === p.id} />
          ))}
        </ul>
      )}
    </SectionCard>
  )
}
