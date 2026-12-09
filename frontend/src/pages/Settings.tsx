// Settings (route needs settings:manage): engine parameters from GET /settings with their defaults (editable with
// settings:manage via PUT /settings) and the medicines VED editor (PATCH /medicines/{id} with medicine:edit).
import { useTranslation } from 'react-i18next'
import { Pill, Settings as SettingsIcon, SlidersHorizontal } from 'lucide-react'
import '@/components/admin/i18n'
import '@/components/sim/i18n'
import { ParamsEditor } from '@/components/admin/ParamsEditor'
import { VedEditor } from '@/components/admin/VedEditor'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { useCan } from '@/stores/auth'

export default function Settings() {
  const { t } = useTranslation()
  const canManage = useCan('settings:manage')
  const canEditMedicine = useCan('medicine:edit')
  const canRecompute = useCan('engine:recompute')
  return (
    <>
      <PageHeader title={t('nav.settings')} icon={SettingsIcon} description={t('settings.description')} />
      <div className="space-y-5">
        <SectionCard title={t('settings.params')} description={t('settings.paramsHint')} icon={SlidersHorizontal}>
          <ParamsEditor canEdit={canManage} canRecompute={canRecompute} />
        </SectionCard>
        <SectionCard title={t('settings.ved')} description={t('settings.vedHint')} icon={Pill} bodyClassName="p-0">
          <VedEditor canEdit={canEditMedicine} />
        </SectionCard>
      </div>
    </>
  )
}
