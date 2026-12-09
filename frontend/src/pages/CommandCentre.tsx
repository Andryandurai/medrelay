// Command Centre (plan 8.3, the main screen): KPI row + sim date / time machine, Network Pulse map with a
// facility drawer, AI briefing, top risks table with Why drawers, proposals awaiting approval and the activity
// feed. Pharmacists get their own facility as the focus (pre-selected on the map, linked in the header), and
// roles without briefing:read see their own alerts where the briefing would be.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, LayoutDashboard, MapPin } from 'lucide-react'
import { ActivityFeed } from '@/components/command/ActivityFeed'
import { AlertsCard } from '@/components/command/AlertsCard'
import { BriefingCard } from '@/components/command/BriefingCard'
import { KpiRow } from '@/components/command/KpiRow'
import { NetworkPulse } from '@/components/command/NetworkPulse'
import { PendingProposals } from '@/components/command/PendingProposals'
import { TopRisksTable } from '@/components/command/TopRisksTable'
import '@/components/command/strings'
import { PageHeader } from '@/components/PageHeader'
import { useAuth, useCan } from '@/stores/auth'

export default function CommandCentre() {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  const focusId = user?.scope === 'FACILITY' ? user.facility_id : null
  const canBriefing = useCan('briefing:read')

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('nav.commandCentre')}
        icon={LayoutDashboard}
        description={
          focusId
            ? t('command.descriptionFacility', {
                name: `${user?.facility_label ? `${user.facility_label} · ` : ''}${user?.facility_name ?? `#${focusId}`}`,
              })
            : t('command.description')
        }
        actions={
          focusId ? (
            <Link
              to={`/facilities/${focusId}`}
              className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line bg-surface px-3 text-sm hover:bg-surface-2"
            >
              <MapPin className="size-4 text-brand" aria-hidden />
              <span className="text-muted">{t('command.focus')}:</span>
              <span className="font-semibold">
                {user?.facility_label ? `${user.facility_label} · ` : ''}
                {user?.facility_name ?? `#${focusId}`}
              </span>
              <ArrowRight className="size-4 text-subtle" aria-hidden />
            </Link>
          ) : undefined
        }
      />

      <KpiRow />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <NetworkPulse focusFacilityId={focusId} />
        {canBriefing ? <BriefingCard /> : <AlertsCard />}
      </div>

      <TopRisksTable limit={10} />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:items-start">
        <PendingProposals limit={4} />
        <ActivityFeed limit={8} />
      </div>
    </div>
  )
}
