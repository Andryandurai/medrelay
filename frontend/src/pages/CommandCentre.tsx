// Command Centre (the main screen): KPI row + sim date / time machine, Network Pulse map with a
// facility drawer, AI briefing, top risks table with Why drawers, proposals awaiting approval and the activity
// feed. Pharmacists get their own facility as the focus (pre-selected on the map, linked in the header), and
// roles without briefing:read see their own alerts where the briefing would be.
// Facility and read-only users get a NextStepCard under the header; NETWORK users get the
// Scenario 0 card (the challenge's A/B/C x X/Y/Z table, live) right after the map/briefing row, plus a header link
// that jumps to it; the sections enter with a short stagger (.mr-stagger, flat under reduced motion).
// A small "Data trust" indicator in the header (GET /quality/summary; links to /data).
import type { MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowRight, LayoutDashboard, MapPin } from 'lucide-react'
import { ActivityFeed } from '@/components/command/ActivityFeed'
import { AlertsCard } from '@/components/command/AlertsCard'
import { BriefingCard } from '@/components/command/BriefingCard'
import { DataTrustIndicator } from '@/components/command/DataTrust'
import { KpiRow } from '@/components/command/KpiRow'
import { NetworkPulse } from '@/components/command/NetworkPulse'
import { NextStepCard } from '@/components/command/NextStepCard'
import { PendingProposals } from '@/components/command/PendingProposals'
import { Scenario0Card, useScenario0Visible } from '@/components/command/Scenario0Card'
import { TopRisksTable } from '@/components/command/TopRisksTable'
import '@/components/command/strings'
import { PageHeader } from '@/components/PageHeader'
import { buttonClasses } from '@/components/ui/button'
import { prefersReducedMotion } from '@/lib/utils'
import { useAuth, useCan } from '@/stores/auth'

function jumpToScenario0(e: MouseEvent<HTMLAnchorElement>) {
  const el = document.getElementById('scenario0')
  if (!el) return
  e.preventDefault()
  el.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' })
  if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '-1')
  el.focus({ preventScroll: true })
}

export default function CommandCentre() {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  const focusId = user?.scope === 'FACILITY' ? user.facility_id : null
  const canBriefing = useCan('briefing:read')
  const s0 = useScenario0Visible()

  return (
    <div className="mr-stagger space-y-5">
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
          <>
            {focusId ? (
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
            ) : s0.show ? (
              <a
                href="#scenario0"
                onClick={jumpToScenario0}
                className={buttonClasses('ghost', 'md', 'min-h-11 text-brand-ink')}
              >
                {t('command.s0.jump')}
                <ArrowDown className="size-4" aria-hidden />
              </a>
            ) : null}
            <DataTrustIndicator />
          </>
        }
      />

      <NextStepCard />

      <KpiRow />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <NetworkPulse focusFacilityId={focusId} />
        {/* contain:size: the map sets the row height; the side card fills it and scrolls (no gap under the map). */}
        {canBriefing ? <BriefingCard className="xl:[contain:size]" /> : <AlertsCard className="xl:[contain:size]" />}
      </div>

      <Scenario0Card />

      <TopRisksTable limit={10} />

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] xl:items-start">
        <PendingProposals limit={4} />
        <ActivityFeed limit={8} />
      </div>
    </div>
  )
}
