// Copilot entry point (shared step).
// <CopilotLauncher/>: the top-bar button "Ask MedRelay" (icon from xl, icon + label + "Ctrl /" from 2xl). Hidden
//   below xl so the sim-date chip keeps its room; there the Help menu (sm+), the mobile menu drawer, the command
//   palette ('Ask MedRelay: "…"') and the shortcuts offer it. Carries data-tour="tour-copilot-launcher" (guided
//   demo). Props: className?, variant? ('bar' | 'menu': a full-width row for menus).
// Every entry point calls useCopilot.getState().openWith().
// <CopilotHost/>: mounted once in AppShell. Owns the global shortcuts (Ctrl+/ or Cmd+/ anywhere; a bare "/" when not
//   typing and no modal is open) and the right-side Drawer that lazy-loads <CopilotPanel initialQuestion onClose/>.
// Open programmatically: useCopilot.getState().openWith(question?) (stores/copilot.ts).
import { lazy, Suspense, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { MessageSquareText } from 'lucide-react'
import { isTypingTarget, useCopilot } from '@/stores/copilot'
import { cn } from '@/lib/utils'
import { Drawer } from '../ui/dialog'
import { Spinner } from '../ui/spinner'
import { TOUR_IDS } from '../tour/steps'

const CopilotPanel = lazy(() => import('./CopilotPanel').then((m) => ({ default: m.CopilotPanel })))

export function CopilotLauncher({ className, variant = 'bar' }: { className?: string; variant?: 'bar' | 'menu' }) {
  const { t } = useTranslation()
  const open = useCopilot((s) => s.open)
  const openWith = useCopilot((s) => s.openWith)
  if (variant === 'menu')
    return (
      <button
        type="button"
        onClick={() => openWith()}
        className={cn(
          'flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-sm font-medium text-ink hover:bg-surface-2',
          className,
        )}
      >
        <MessageSquareText className="size-5 text-brand" aria-hidden />
        {t('copilotLauncher.label')}
      </button>
    )
  return (
    <button
      type="button"
      data-tour={TOUR_IDS.copilotLauncher}
      onClick={() => openWith()}
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-keyshortcuts="Control+/ /"
      aria-label={t('copilotLauncher.label')}
      title={t('copilotLauncher.title')}
      className={cn(
        'hidden min-h-11 min-w-11 items-center justify-center gap-2 rounded-lg text-muted hover:bg-surface-2 hover:text-ink xl:inline-flex',
        '2xl:border 2xl:border-line 2xl:bg-surface 2xl:px-3 2xl:text-ink',
        className,
      )}
    >
      <MessageSquareText className="size-5 shrink-0 text-brand" aria-hidden />
      <span className="hidden text-sm font-medium whitespace-nowrap 2xl:inline">{t('copilotLauncher.label')}</span>
      <kbd className="hidden rounded border border-line-strong px-1.5 font-sans text-[11px] font-semibold text-muted 2xl:inline">
        Ctrl /
      </kbd>
    </button>
  )
}

export function CopilotHost() {
  const { t } = useTranslation()
  const open = useCopilot((s) => s.open)
  const nonce = useCopilot((s) => s.nonce)
  const initialQuestion = useCopilot((s) => s.initialQuestion)
  const close = useCopilot((s) => s.close)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.key !== '/' || e.altKey) return
      const state = useCopilot.getState()
      const modalOpen = !!document.querySelector('[role="dialog"][aria-modal="true"]')
      if (e.ctrlKey || e.metaKey) {
        // Ctrl+/ toggles; it does not open on top of another modal (palette, dialogs).
        if (!state.open && modalOpen) return
        e.preventDefault()
        state.toggle()
        return
      }
      if (state.open || modalOpen || e.shiftKey || isTypingTarget(document.activeElement)) return
      e.preventDefault()
      state.openWith()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  return (
    <Drawer open={open} onClose={close} side="right" width="30rem" title={t('copilotLauncher.drawerTitle')}>
      <Suspense
        fallback={
          <div className="flex justify-center p-8">
            <Spinner size={24} />
          </div>
        }
      >
        <CopilotPanel key={nonce} initialQuestion={initialQuestion} onClose={close} />
      </Suspense>
    </Drawer>
  )
}
