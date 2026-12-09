// BriefingCard (Command Centre): the daily AI briefing (GET /briefing?lang=<UI language>, perm briefing:read).
// Each item shows its severity (RiskChip), title, text and a one-click action that navigates in the app.
// Props: className. Users without briefing:read see a short note instead.
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Sparkles } from 'lucide-react'
import { useBriefing } from '@/api/hooks'
import type { BriefingItem } from '@/api/types'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { Button } from '@/components/ui/button'
import { SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { useCan } from '@/stores/auth'
import { cn } from '@/lib/utils'
import './strings'

/** In-app destination for a briefing item's action. */
export function briefingHref(item: Pick<BriefingItem, 'action' | 'facility' | 'medicine'>): string {
  const { type, id } = item.action
  const fm = item.facility && item.medicine ? `/medicine/${item.facility.id}/${item.medicine.id}` : null
  switch (type) {
    case 'OPEN_PROPOSAL':
      return id ? `/redistribution?proposal=${encodeURIComponent(id)}` : '/redistribution'
    case 'OPEN_RISK':
      return fm ?? (item.facility ? `/facilities/${item.facility.id}` : '/')
    case 'OPEN_EXPIRY': {
      // id is the expiry row id: the Expiry Radar preselects it via ?item=.
      const qs = new URLSearchParams()
      if (item.facility) qs.set('facility_id', String(item.facility.id))
      if (id) qs.set('item', id)
      const s = qs.toString()
      return s ? `/expiry?${s}` : '/expiry'
    }
    case 'OPEN_PROCUREMENT':
      return item.facility ? `/procurement?facility_id=${item.facility.id}` : '/procurement'
    default:
      return fm ?? '/'
  }
}

export function BriefingCard({ className }: { className?: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const can = useCan('briefing:read')
  const q = useBriefing(undefined, { enabled: can })
  const b = q.data

  return (
    <SectionCard
      title={t('command.briefingTitle')}
      icon={Sparkles}
      description={b?.headline ?? t('command.briefingDesc')}
      className={className}
      bodyClassName="xl:max-h-[440px] xl:overflow-y-auto"
      actions={
        b && (
          <span
            className={cn(
              'rounded-md px-1.5 py-0.5 text-[11px] font-bold tracking-wider ring-1 ring-inset',
              b.method === 'LLM' ? 'bg-brand-soft text-brand-ink ring-brand/30' : 'bg-surface-2 text-muted ring-line-strong',
            )}
            title={t('why.methodHint')}
          >
            {b.method === 'LLM' ? t('why.llm') : t('why.template')}
          </span>
        )
      }
    >
      {!can ? (
        <p className="text-sm text-muted">{t('command.briefingNoAccess')}</p>
      ) : q.isLoading ? (
        <div className="space-y-4" aria-busy="true">
          <span className="sr-only">{t('common.loading')}</span>
          <SkeletonText lines={3} />
          <SkeletonText lines={3} />
        </div>
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : !b || b.items.length === 0 ? (
        <EmptyState compact icon={Sparkles} title={t('command.briefingEmpty')} />
      ) : (
        <ol className="space-y-3">
          {[...b.items]
            .sort((x, y) => x.rank - y.rank)
            .slice(0, 5)
            .map((it) => (
              <li key={`${it.rank}-${it.title}`} className="rounded-lg border border-line p-3">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-sm leading-5 font-semibold">
                    <span className="mr-1.5 text-subtle tabular-nums">{it.rank}.</span>
                    {it.title}
                  </p>
                  <RiskChip level={it.severity} size="sm" />
                </div>
                <p className="mt-1 line-clamp-3 text-sm leading-5 text-muted" title={it.text}>{it.text}</p>
                <Button
                  variant="link"
                  size="sm"
                  className="mt-1 min-h-9"
                  onClick={() => navigate(briefingHref(it))}
                >
                  {it.action.label}
                  <ArrowRight className="size-4" aria-hidden />
                </Button>
              </li>
            ))}
        </ol>
      )}
    </SectionCard>
  )
}
