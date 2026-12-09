// Shared placeholder body for screens that page agents have not built yet. Delete usages as pages land.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Hammer, type LucideIcon } from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState } from '@/components/ui/states'

export function Placeholder({ title, icon, children }: { title: string; icon?: LucideIcon; children?: ReactNode }) {
  const { t } = useTranslation()
  return (
    <>
      <PageHeader title={title} icon={icon} />
      <div className="rounded-xl border border-dashed border-line-strong bg-surface">
        <EmptyState icon={Hammer} title={title} description={t('common.beingBuilt')} />
        {children}
      </div>
    </>
  )
}
