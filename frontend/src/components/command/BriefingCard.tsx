// BriefingCard (Command Centre): the daily AI briefing (GET /briefing?lang=<UI language>, perm briefing:read).
// Each item shows its severity (RiskChip), title, text and a one-click action that navigates in the app.
// Props: className. Users without briefing:read see a short note instead.
// The headline is a 15 px lead block; items are quiet boxes with a rank disc; a 'Read in Tamil'
// toggle (same as the WhyPanel's) re-fetches only this card in the other language; hovering or focusing an item
// spotlights its facility on the Network Pulse map (mapFocus store).
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Languages, Sparkles } from 'lucide-react'
import { useBriefing } from '@/api/hooks'
import type { BriefingItem, Lang } from '@/api/types'
import { RiskChip } from '@/components/RiskChip'
import { SectionCard } from '@/components/SectionCard'
import { Button } from '@/components/ui/button'
import { Skeleton, SkeletonText } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/states'
import { useCan } from '@/stores/auth'
import { cn } from '@/lib/utils'
import { useMapFocus } from './mapFocus'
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
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const can = useCan('briefing:read')
  const ui: Lang = i18n.language === 'ta' ? 'ta' : 'en'
  const [langOverride, setLangOverride] = useState<Lang | null>(null)
  const shownLang = langOverride ?? ui
  const q = useBriefing(langOverride ?? undefined, { enabled: can })
  const b = q.data
  const setHover = useMapFocus((s) => s.setHover)
  // Never leave a spotlight behind when the card unmounts (route change).
  useEffect(() => () => setHover(null), [setHover])

  const toTamil = shownLang !== 'ta'
  const readLabel = toTamil ? t('why.readIn') : t('why.readInEn', { lng: 'ta' })
  const tamil = shownLang === 'ta'

  return (
    <SectionCard
      title={t('command.briefingTitle')}
      icon={Sparkles}
      description={t('command.briefingDesc')}
      className={className}
      bodyClassName="xl:max-h-[440px] xl:overflow-y-auto"
      actions={
        b && (
          <>
            <button
              type="button"
              lang="ta"
              onClick={() => {
                const target: Lang = toTamil ? 'ta' : 'en'
                setLangOverride(target === ui ? null : target)
              }}
              className="-my-2 inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-sm font-medium text-brand-ink hover:bg-surface-2"
            >
              <Languages className="size-4" aria-hidden />
              {readLabel}
            </button>
            <span
              className={cn(
                'rounded-md px-1.5 py-0.5 text-[11px] font-bold tracking-wider ring-1 ring-inset',
                b.method === 'LLM'
                  ? 'bg-brand-soft text-brand-ink ring-brand/30'
                  : 'bg-surface-2 text-muted ring-line-strong',
              )}
              title={t('why.methodHint')}
            >
              {b.method === 'LLM' ? t('why.llm') : t('why.template')}
            </span>
          </>
        )
      }
    >
      {!can ? (
        <p className="text-sm text-muted">{t('command.briefingNoAccess')}</p>
      ) : q.isLoading ? (
        <div className="space-y-4" aria-busy="true">
          <span className="sr-only">{t('common.loading')}</span>
          <Skeleton className="h-16 rounded-lg" />
          <SkeletonText lines={3} />
          <SkeletonText lines={3} />
        </div>
      ) : q.isError ? (
        <ErrorState compact error={q.error} onRetry={() => q.refetch()} />
      ) : !b || b.items.length === 0 ? (
        <EmptyState compact icon={Sparkles} title={t('command.briefingEmpty')} />
      ) : (
        <div lang={shownLang}>
          {b.headline && (
            <p
              className={cn(
                'mb-3 flex gap-2.5 rounded-lg bg-brand-soft/60 p-3 text-[15px] leading-6 font-medium text-ink',
                tamil && 'leading-[1.7]',
              )}
            >
              <Sparkles className="mt-1 size-4.5 shrink-0 text-brand-ink" aria-hidden />
              <span>{b.headline}</span>
            </p>
          )}
          <ol className="space-y-3">
            {[...b.items]
              .sort((x, y) => x.rank - y.rank)
              .slice(0, 5)
              .map((it) => (
                <li
                  key={`${it.rank}-${it.title}`}
                  className="rounded-lg border border-line p-3 transition-colors duration-150 hover:border-line-strong"
                  onMouseEnter={() => setHover(it.facility?.id ?? null)}
                  onMouseLeave={() => setHover(null)}
                  onFocus={() => setHover(it.facility?.id ?? null)}
                  onBlur={() => setHover(null)}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p
                      className={cn('flex min-w-0 gap-2 text-sm font-semibold', tamil ? 'leading-[1.7]' : 'leading-5')}
                    >
                      <span className="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-2 text-xs font-semibold text-muted tabular-nums">
                        {it.rank}
                      </span>
                      <span className="line-clamp-3 min-w-0 pt-0.5" title={it.title}>
                        {it.title}
                      </span>
                    </p>
                    <RiskChip level={it.severity} size="sm" />
                  </div>
                  <p
                    className={cn('mt-1 line-clamp-2 text-sm text-muted', tamil ? 'leading-[1.7]' : 'leading-5')}
                    title={it.text}
                  >
                    {it.text}
                  </p>
                  <Button
                    variant="link"
                    size="sm"
                    className="group/act mt-1 min-h-11"
                    onClick={() => navigate(briefingHref(it))}
                  >
                    {it.action.label}
                    <ArrowRight
                      className="size-4 transition-transform duration-150 group-hover/act:translate-x-0.5"
                      aria-hidden
                    />
                  </Button>
                </li>
              ))}
          </ol>
        </div>
      )}
    </SectionCard>
  )
}
