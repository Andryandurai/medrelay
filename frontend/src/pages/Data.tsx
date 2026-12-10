// Data & trust (/data, open to every signed-in role; docs/engines/trust.md + signals.md 2.6).
// Tabs (kept in the URL as ?tab=uploads|quality|integrity so links and the guided demo can open one directly):
// - Uploads (upload:manage; the history and reports are also open to audit:read): CSV templates, dry-run validation
//   report with per-row errors/warnings (downloadable), Apply, history, and the validator's error-injection check.
// - Data quality (every role, scoped by the API): issues by kind/severity, per-facility trust scores, stale facilities.
// - Audit integrity (audit:read): GET /audit/verify badge and facts, "Create checkpoint" receipt, verify a saved
//   receipt. The card carries data-tour 'tour-audit-verify'.
// The header shows the chain badge for audit:read users on every tab.
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { DatabaseZap } from 'lucide-react'
import '@/components/data/i18n'
import { useAuditVerify, useQualitySummary, useUploads } from '@/api/hooks'
import { AuditIntegrityCard, IntegrityBadge } from '@/components/data/AuditIntegrity'
import { QualityPanel } from '@/components/data/QualityPanel'
import { UploadsPanel } from '@/components/data/UploadsPanel'
import { ValidatorEvaluation } from '@/components/data/ValidatorEvaluation'
import { PageHeader } from '@/components/PageHeader'
import { TabPanel, Tabs } from '@/components/ui/tabs'
import { useCan } from '@/stores/auth'

type Tab = 'uploads' | 'quality' | 'integrity'

export default function Data() {
  const { t } = useTranslation()
  const canManage = useCan('upload:manage')
  const canAudit = useCan('audit:read')
  const canRecompute = useCan('engine:recompute')
  const canSeeUploads = canManage || canAudit
  const [params, setParams] = useSearchParams()

  const available: Tab[] = [
    ...(canSeeUploads ? (['uploads'] as Tab[]) : []),
    'quality',
    ...(canAudit ? (['integrity'] as Tab[]) : []),
  ]
  // Default: Data quality (every role; the Command Centre's data-trust link lands here). ?tab= opens the others.
  const fallback: Tab = 'quality'
  const requested = params.get('tab') as Tab | null
  const tab: Tab = requested && available.includes(requested) ? requested : fallback
  const setTab = (v: string) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p)
        next.set('tab', v)
        return next
      },
      { replace: true },
    )

  // Shared caches with the panels (same keys), used here for the tab counts and the header badge.
  const summary = useQualitySummary()
  const uploads = useUploads({ limit: 50 }, { enabled: canSeeUploads })
  const verify = useAuditVerify({ enabled: canAudit })

  const tabs = available.map((v) => ({
    value: v,
    label: t(`dataTrust.tabs.${v}`),
    count: v === 'quality' ? summary.data?.total : v === 'uploads' ? uploads.data?.length : undefined,
  }))

  const badgeText = verify.data
    ? verify.data.ok
      ? t('dataTrust.integrity.intact')
      : verify.data.first_bad_id != null
        ? t('dataTrust.integrity.broken', { id: verify.data.first_bad_id })
        : t('dataTrust.integrity.brokenNoId')
    : t('dataTrust.integrity.checking')

  return (
    <>
      <PageHeader
        title={t('nav.data')}
        icon={DatabaseZap}
        description={t('dataTrust.description')}
        actions={
          canAudit && (
            <button
              type="button"
              onClick={() => setTab('integrity')}
              className="inline-flex min-h-11 items-center rounded-lg px-1 hover:bg-surface-2"
              aria-label={`${t('dataTrust.integrity.title')}: ${badgeText}`}
            >
              <IntegrityBadge data={verify.data} loading={verify.isLoading} error={verify.error} />
            </button>
          )
        }
      />
      {!canSeeUploads && <p className="mb-4 text-sm text-muted">{t('dataTrust.roleNote')}</p>}
      {available.length > 1 && (
        <Tabs
          tabs={tabs}
          value={tab}
          onValueChange={setTab}
          ariaLabel={t('dataTrust.tabsLabel')}
          idPrefix="data-tab"
          className="mb-5 [scrollbar-width:none]"
        />
      )}
      <TabPanel value={tab} idPrefix="data-tab">
        {tab === 'uploads' && canSeeUploads && (
          <div className="space-y-5">
            <UploadsPanel canManage={canManage} canRecompute={canRecompute} />
            <ValidatorEvaluation />
          </div>
        )}
        {tab === 'quality' && <QualityPanel />}
        {tab === 'integrity' && canAudit && <AuditIntegrityCard />}
      </TabPanel>
    </>
  )
}
