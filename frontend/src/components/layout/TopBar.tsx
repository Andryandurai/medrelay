// TopBar: mobile menu button, sim-date chip (GET /sim/state) + "+1 day" (sim:control), command-palette trigger
// (Ctrl K), "Ask MedRelay" copilot launcher (md+, Ctrl /), Help (guided demo + palette), language switch, dark-mode
// toggle, alerts bell, user menu.
// A thin indeterminate "Engines running" bar sits on the bottom edge while any sim/engine mutation runs
// (mutation keys ['sim', ...] and ['engine', ...] in api/hooks.ts). Props: onOpenMenu (opens the mobile nav drawer).
import { useIsMutating } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { CalendarDays, CircleHelp, Menu, MessageSquareText, Moon, PlayCircle, Search, Sun } from 'lucide-react'
import { useSimAdvance, useSimState } from '@/api/hooks'
import { LANGS, setLanguage, type UiLang } from '@/i18n'
import { formatDate, formatShortDate } from '@/lib/format'
import { useCan } from '@/stores/auth'
import { useCopilot } from '@/stores/copilot'
import { useTour } from '@/stores/tour'
import { useUi } from '@/stores/ui'
import { cn } from '@/lib/utils'
import { Button } from '../ui/button'
import { Skeleton } from '../ui/skeleton'
import { toast } from '../ui/toast'
import { Popover } from '../ui/popover'
import { CopilotLauncher } from '../copilot/CopilotLauncher'
import { AlertsBell } from './AlertsBell'
import { usePalette } from './CommandPalette'
import { UserMenu } from './UserMenu'

export function SimDateChip() {
  const { t, i18n } = useTranslation()
  const sim = useSimState()
  const canSim = useCan('sim:control')
  const advance = useSimAdvance()
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <Link
        to="/time-machine"
        className="inline-flex min-h-11 min-w-0 items-center gap-2 overflow-hidden rounded-lg border border-line bg-surface px-2.5 text-sm hover:bg-surface-2"
        title={t('topbar.simDateTitle')}
      >
        {/* Hidden on phones so the date itself fits next to '+1 day' (also in Tamil). */}
        <CalendarDays className="hidden size-4 shrink-0 text-brand sm:block" aria-hidden />
        <span className="sr-only">{t('topbar.simDate')}: </span>
        <span aria-hidden className="hidden text-[11px] font-semibold tracking-wider text-subtle uppercase sm:inline">
          {t('topbar.simShort')}
        </span>
        {sim.isLoading ? (
          <Skeleton className="h-4 w-20" />
        ) : (
          <span
            key={sim.data?.current_sim_date ?? 'none'}
            className="inline-block min-w-0 animate-tick truncate font-semibold tabular-nums"
          >
            <span className="hidden sm:inline">
              {sim.data ? formatDate(sim.data.current_sim_date, i18n.language) : '—'}
            </span>
            <span className="sm:hidden">
              {sim.data ? formatShortDate(sim.data.current_sim_date, i18n.language) : '—'}
            </span>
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
          title={t('topbar.plusDayTitle')}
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
          aria-label={l.short === l.label ? undefined : `${l.short}, ${l.label}`}
          onClick={() => void setLanguage(l.code)}
          className={cn(
            'inline-flex min-h-10 min-w-10 items-center justify-center rounded-md px-2 text-xs font-semibold transition-colors duration-150',
            l.code === 'ta' && 'min-w-14 text-[13px]',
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

/** Help: start the guided demo, ask the copilot, or open the command palette. The button is the tour's focus-return
 * target. */
export function HelpMenu() {
  const { t } = useTranslation()
  const start = useTour((s) => s.start)
  const openPalette = usePalette((s) => s.setOpen)
  const openCopilot = useCopilot((s) => s.openWith)
  return (
    <Popover
      label={t('topbar.help')}
      className="w-72 py-2"
      trigger={(p) => (
        <button
          type="button"
          id="mr-help-button"
          {...p}
          aria-label={t('topbar.help')}
          className="inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink"
        >
          <CircleHelp className="size-5" aria-hidden />
        </button>
      )}
    >
      {(close) => (
        <ul>
          <li>
            <button
              type="button"
              className="flex min-h-11 w-full items-center gap-3 px-4 text-left text-sm font-medium hover:bg-surface-2"
              onClick={() => {
                close()
                start()
              }}
            >
              <PlayCircle className="size-4 text-brand" aria-hidden />
              {t('topbar.takeTour')}
            </button>
          </li>
          <li>
            <button
              type="button"
              className="flex min-h-11 w-full items-center gap-3 px-4 text-left text-sm hover:bg-surface-2"
              onClick={() => {
                close()
                openPalette(true)
              }}
            >
              <Search className="size-4 text-muted" aria-hidden />
              {t('topbar.searchJump')}
            </button>
          </li>
          <li>
            <button
              type="button"
              className="flex min-h-11 w-full items-center gap-3 px-4 text-left text-sm hover:bg-surface-2"
              onClick={() => {
                close()
                openCopilot()
              }}
            >
              <MessageSquareText className="size-4 text-muted" aria-hidden />
              {t('copilotLauncher.title')}
            </button>
          </li>
        </ul>
      )}
    </Popover>
  )
}

/** Opens the command palette: a search-field look on xl+ (it would crowd the bar below that), an icon button below. */
export function PaletteTrigger() {
  const { t } = useTranslation()
  const setOpen = usePalette((s) => s.setOpen)
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="hidden min-h-11 w-56 items-center gap-2 rounded-lg border border-line bg-surface-2 px-3 text-sm text-muted hover:border-line-strong xl:inline-flex"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="flex-1 truncate text-left">{t('palette.trigger')}</span>
        <kbd className="rounded border border-line-strong px-1.5 font-sans text-[11px] font-semibold">Ctrl K</kbd>
      </button>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t('palette.open')}
        className="inline-flex size-11 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink xl:hidden"
      >
        <Search className="size-5" aria-hidden />
      </button>
    </>
  )
}

export function TopBar({ onOpenMenu }: { onOpenMenu: () => void }) {
  const { t } = useTranslation()
  const running =
    useIsMutating({ predicate: (m) => ['sim', 'engine'].includes(String(m.options.mutationKey?.[0])) }) > 0
  return (
    <header className="sticky top-[var(--mr-ribbon-h)] z-30 flex h-16 items-center gap-2 border-b border-line bg-surface/90 px-3 backdrop-blur sm:px-4">
      <button
        type="button"
        onClick={onOpenMenu}
        aria-label={t('nav.menu')}
        className="inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink lg:hidden"
      >
        <Menu className="size-5" aria-hidden />
      </button>
      <SimDateChip />
      {/* Below sm the bar only has room for the essentials (390 px with '+1 day'): Help sits with the language and
          theme controls, which live in the menu drawer there; the palette (search icon) still offers the guided
          demo, and Help's "Search and jump" opens the same palette. */}
      <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
        <PaletteTrigger />
        <CopilotLauncher />
        <div className="hidden items-center gap-1 sm:flex sm:gap-2">
          <HelpMenu />
          <LanguageSwitch />
          <ThemeToggle />
        </div>
        <AlertsBell />
        <UserMenu />
      </div>
      {running && (
        <div
          role="progressbar"
          aria-label={t('topbar.enginesRunning')}
          className="absolute inset-x-0 -bottom-px h-0.5 overflow-hidden"
        >
          <div className="mr-indeterminate" />
        </div>
      )}
    </header>
  )
}
