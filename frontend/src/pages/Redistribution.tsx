// Redistribution Studio: proposals list | route map | constraint checklist + actions, plus the Why panel.
// Selection is synced with ?proposal=<id> (shareable, used by alerts and the Why panel links).
// Filters: status group (default: awaiting approval), medicine (server-side), urgency (receiver risk level).
// The checks card is the guided demo's 'checks' target; the proposals card header explains how
// priority is ranked (tooltip on hover and keyboard focus); the description adds one calm line that the simulated
// clock never approves anything (backend D32: advancing days without approving lets new risks accumulate).
// Optimiser (docs/engines/optim.md): a compact optimiser strip (GET /proposals/solver-stats, not for pharmacists) above
// the grid; under the route map an "Alternatives considered" panel (the proposal detail's `alternatives`, tour target
// tour-studio-alternatives); a Trace button on the selected proposal (GET /trace/proposal/{id}).
import { useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { ArrowLeftRight, Info, MousePointerClick } from 'lucide-react'
import { useProposal, useProposals } from '@/api/hooks'
import type { Level, Proposal } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { PageHeader } from '@/components/PageHeader'
import { levelRank, RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { WhyPanel } from '@/components/WhyPanel'
import { AlternativesPanel } from '@/components/studio/AlternativesPanel'
import { ProposalActions } from '@/components/studio/ProposalActions'
import { ProposalFilters, ProposalList } from '@/components/studio/ProposalList'
import { RouteMap } from '@/components/studio/RouteMap'
import { STATUS_GROUPS, type StatusGroupKey } from '@/components/studio/shared'
import { SolverStrip } from '@/components/studio/SolverStrip'
import { TraceButton } from '@/components/trace'
import { SkeletonText } from '@/components/ui/skeleton'
import { Tooltip } from '@/components/ui/tooltip'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { prefersReducedMotion } from '@/lib/utils'
import '@/components/studio/i18n'

const isGroup = (v: string | null): v is StatusGroupKey => STATUS_GROUPS.some((g) => g.key === v)

export default function Redistribution() {
  const { t } = useTranslation()
  const priorityHintId = useId()
  const [params, setParams] = useSearchParams()
  const selectedParam = params.get('proposal')
  const selectedId = selectedParam && /^\d+$/.test(selectedParam) ? Number(selectedParam) : undefined
  const statusParam = params.get('status')
  const [statusGroup, setStatusGroup] = useState<StatusGroupKey>(isGroup(statusParam) ? statusParam : 'open')
  const [medicineId, setMedicineId] = useState<number | undefined>(() => {
    const m = params.get('medicine')
    return m && /^\d+$/.test(m) ? Number(m) : undefined
  })
  const [urgency, setUrgency] = useState<Level | ''>('')

  const statuses = STATUS_GROUPS.find((g) => g.key === statusGroup)?.statuses
  const list = useProposals({ status: statuses?.join(','), medicine_id: medicineId }, { keepPrevious: true })
  const proposals = useMemo(() => {
    const rows = (list.data ?? []).filter((p) => !urgency || p.receiver_level === urgency)
    return rows.sort(
      (a, b) => levelRank(a.receiver_level) - levelRank(b.receiver_level) || b.score - a.score || a.id - b.id,
    )
  }, [list.data, urgency])

  const select = (id: number | undefined, replace = false) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (id === undefined) next.delete('proposal')
        else next.set('proposal', String(id))
        return next
      },
      { replace },
    )

  // Auto-select the most urgent proposal on wide screens when nothing is selected yet.
  useEffect(() => {
    if (selectedId !== undefined || !proposals.length) return
    if (typeof window !== 'undefined' && window.matchMedia?.('(min-width: 1024px)').matches)
      select(proposals[0].id, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `select` is rebuilt each render; re-run only when the selection or list changes
  }, [selectedId, proposals])

  const fromList = proposals.find((p) => p.id === selectedId) ?? list.data?.find((p) => p.id === selectedId)
  const detail = useProposal(selectedId, { enabled: selectedId !== undefined })
  const proposal: Proposal | undefined = detail.data ?? fromList

  return (
    <>
      <PageHeader
        title={t('nav.redistribution')}
        icon={ArrowLeftRight}
        description={`${t('wf.studio.description')} ${t('wf.studio.clockNote')}`}
      />
      <SolverStrip className="mb-4" />
      <div className="grid gap-4 lg:grid-cols-[19rem_minmax(0,1fr)] xl:grid-cols-[20rem_minmax(0,1fr)_minmax(0,24rem)]">
        <SectionCard
          title={t('wf.studio.proposals')}
          description={list.data ? t('wf.studio.count', { count: proposals.length }) : undefined}
          actions={
            <Tooltip content={t('wf.studio.priorityHint')} side="bottom" align="end">
              <button
                type="button"
                aria-label={t('wf.studio.priorityHow')}
                aria-describedby={priorityHintId}
                className="inline-flex size-9 items-center justify-center rounded-lg text-subtle transition-colors duration-150 hover:bg-surface-2 hover:text-ink pointer-coarse:size-11"
              >
                <Info className="size-4" aria-hidden />
              </button>
              <span id={priorityHintId} className="sr-only">
                {t('wf.studio.priorityHint')}
              </span>
            </Tooltip>
          }
          className="self-start lg:row-span-2 xl:row-span-1"
          bodyClassName="space-y-3"
        >
          <ProposalFilters
            medicineId={medicineId}
            onMedicineChange={setMedicineId}
            statusGroup={statusGroup}
            onStatusGroupChange={setStatusGroup}
            urgency={urgency}
            onUrgencyChange={setUrgency}
          />
          <div className="lg:max-h-[calc(100vh-22rem)] lg:overflow-y-auto lg:pr-1">
            <ProposalList
              proposals={list.data ? proposals : undefined}
              loading={list.isLoading}
              error={list.error}
              onRetry={() => list.refetch()}
              selectedId={selectedId}
              onSelect={(id) => {
                select(id)
                // Narrow screens stack the panes: bring the selected proposal's detail into view.
                if (typeof window !== 'undefined' && !window.matchMedia?.('(min-width: 1024px)').matches)
                  requestAnimationFrame(() =>
                    document
                      .getElementById('studio-detail')
                      ?.scrollIntoView?.({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' }),
                  )
              }}
            />
          </div>
        </SectionCard>

        {selectedId === undefined ? (
          <SectionCard title={t('wf.studio.route')} className="lg:col-start-2 xl:col-span-2">
            <EmptyState
              icon={MousePointerClick}
              title={t('wf.studio.pickTitle')}
              description={t('wf.studio.pickHint')}
            />
          </SectionCard>
        ) : !proposal ? (
          <SectionCard title={t('wf.studio.route')} className="lg:col-start-2 xl:col-span-2">
            {detail.error ? (
              <ErrorState error={detail.error} onRetry={() => detail.refetch()} />
            ) : (
              <div aria-busy="true">
                <span className="sr-only">{t('common.loading')}</span>
                <SkeletonText lines={6} />
              </div>
            )}
          </SectionCard>
        ) : (
          <>
            <div
              id="studio-detail"
              className="flex min-w-0 scroll-mt-12 flex-col gap-4 lg:col-start-2 xl:col-start-2 xl:row-start-1"
            >
              <SectionCard
                title={<MedicineName medicine={proposal.medicine} showMeta />}
                actions={
                  <>
                    <TraceButton
                      type="proposal"
                      id={proposal.id}
                      what={`${proposal.from_facility.name} → ${proposal.to_facility.name}`}
                    />
                    <RiskChip level={proposal.receiver_level} />
                  </>
                }
              >
                <RouteMap proposal={proposal} />
              </SectionCard>
              {!detail.error && (
                <AlternativesPanel
                  key={proposal.id}
                  proposal={
                    detail.data?.id === proposal.id
                      ? { ...detail.data, alternatives: detail.data.alternatives ?? [] }
                      : { ...proposal, alternatives: undefined }
                  }
                />
              )}
              <SectionCard title={t('why.title')}>
                <WhyPanel subject_type="proposal" subject_id={proposal.id} />
              </SectionCard>
            </div>
            <SectionCard
              title={t('checks.title')}
              tourId="checks"
              className="self-start lg:col-start-2 xl:col-start-3 xl:row-start-1"
            >
              <ProposalActions key={proposal.id} proposal={proposal} />
            </SectionCard>
          </>
        )}
      </div>
    </>
  )
}
