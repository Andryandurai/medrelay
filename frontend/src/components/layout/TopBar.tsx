// TopBar: mobile menu button, sim-date chip (GET /sim/state) + "+1 day" (sim:control), language switch,
// dark-mode toggle, alerts bell, user menu. Props: onOpenMenu (opens the mobile nav drawer).
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { CalendarDays, Menu, Moon, Sun } from 'lucide-react'
import { useSimAdvance, useSimState } from '@/api/hooks'
import { LANGS, setLanguage, type UiLang } from '@/i18n'
import { formatDate, formatShortDate } from '@/lib/format'
import { useCan } from '@/stores/auth'
import { useUi } from '@/stores/ui'
import { cn } from '@/lib/utils'
import { Button } from '../ui/button'
import { Skeleton } from '../ui/skeleton'
import { toast } from '../ui/toast'
import { AlertsBell } from './AlertsBell'
import { UserMenu } from './UserMenu'

export function SimDateChip() {
  const { t, i18n } = useTranslation()
  const sim = useSimState()
  const canSim = useCan('sim:control')
  const advance = useSimAdvance()
  return (
    <div className="flex items-center gap-1.5">
      <Link
        to="/time-machine"
        className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line bg-surface px-2.5 text-sm hover:bg-surface-2"
        title={t('topbar.simDate')}
      >
        <CalendarDays className="size-4 text-brand" aria-hidden />
        <span className="sr-only">{t('topbar.simDate')}: </span>
        {sim.isLoading ? (
          <Skeleton className="h-4 w-20" />
        ) : (
          <span className="font-semibold tabular-nums">
            <span className="hidden sm:inline">{sim.data ? formatDate(sim.data.current_sim_date, i18n.language) : '—'}</span>
            <span className="sm:hidden">{sim.data ? formatShortDate(sim.data.current_sim_date, i18n.language) : '—'}</span>
          </span>
        )}
        {!!sim.data?.active_scenarios.length && (
          <span className="hidden rounded-full bg-medium-soft px-1.5 text-[11px] font-semibold text-medium-fg sm:inline">
            {sim.data.active_scenarios.length}
          </span>
        )}
      </Link>
      {canSim && (
        <Button
          variant="outline"
          size="md"
          className="px-3"
          loading={advance.isPending}
          onClick={() =>
            advance.mutate(1, {
              onSuccess: (d) =>
                toast.success(
                  t('topbar.advanced', { date: formatDate(d.state.current_sim_date, i18n.language) }),
                  t('topbar.events', { count: d.events.length }),
                ),
              onError: (e) => toast.error(e),
            })
          }
        >
          {advance.isPending ? t('topbar.advancing') : t('topbar.plusDay')}
        </Button>
      )}
    </div>
  )
}

export function LanguageSwitch() {
  const { t, i18n } = useTranslation()
  const current = (i18n.resolvedLanguage ?? i18n.language) as UiLang
  return (
    <div role="group" aria-label={t('topbar.language')} className="inline-flex rounded-lg border border-line p-0.5">
      {LANGS.map((l) => (
        <button
          key={l.code}
          type="button"
          lang={l.code}
          aria-pressed={current === l.code}
          aria-label={l.label}
          onClick={() => void setLanguage(l.code)}
          className={cn(
            'inline-flex min-h-9 min-w-9 items-center justify-center rounded-md px-2 text-xs font-semibold transition-colors duration-150',
            current === l.code ? 'bg-brand text-brand-fg' : 'text-muted hover:text-ink',
          )}
        >
          {l.short}
        </button>
      ))}
    </div>
  )
}

export function ThemeToggle() {
  const { t } = useTranslation()
  const theme = useUi((s) => s.theme)
  const toggle = useUi((s) => s.toggleTheme)
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={dark ? t('topbar.lightMode') : t('topbar.darkMode')}
      aria-pressed={dark}
      className="inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink"
    >
      {dark ? <Sun className="size-5" aria-hidden /> : <Moon className="size-5" aria-hidden />}
    </button>
  )
}

export function TopBar({ onOpenMenu }: { onOpenMenu: () => void }) {
  const { t } = useTranslation()
  return (
    <header className="sticky top-[var(--mr-ribbon-h)] z-30 flex h-16 items-center gap-2 border-b border-line bg-surface/90 px-3 backdrop-blur sm:px-4">
      <button
        type="button"
        onClick={onOpenMenu}
        aria-label={t('nav.menu')}
        className="inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink lg:hidden"
      >
        <Menu className="size-5" aria-hidden />
      </button>
      <SimDateChip />
      <div className="ml-auto flex items-center gap-1 sm:gap-2">
        <div className="hidden items-center gap-1 sm:flex sm:gap-2">
          <LanguageSwitch />
          <ThemeToggle />
        </div>
        <AlertsBell />
        <UserMenu />
      </div>
    </header>
  )
}
