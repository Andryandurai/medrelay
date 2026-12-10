// Dialog (centred modal) and Drawer (side/bottom sheet). Rendered in a portal; Escape and backdrop close;
// focus moves into the panel on open and returns to the trigger on close; Tab is trapped inside.
// Dialog props: open, onClose, title, description?, children, footer?, size? (sm|md|lg), className.
// Drawer props: open, onClose, title, side? (right|left|bottom), width? (css), children, footer?, className,
// focusableBody? (the scrolling body becomes a named, focusable region, for content with no focusable controls).
import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { cn } from '@/lib/utils'

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** Rendered controls only: a control inside a display:none block (e.g. a breakpoint-hidden group) cannot take focus,
 * so it must not be the first or last stop of the Tab trap. jsdom has no checkVisibility and keeps every control. */
const visible = (el: HTMLElement) => el.checkVisibility?.() ?? true

/** Modal behaviour shared by Dialog, Drawer and the command palette: focus in, Tab trap, Esc, scroll lock, focus return. */
export function useModal(open: boolean, onClose: () => void) {
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  useEffect(() => {
    if (!open) return
    const prev = document.activeElement as HTMLElement | null
    const panel = panelRef.current
    const first =
      panel?.querySelector<HTMLElement>('[data-autofocus]') ??
      Array.from(panel?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []).find(visible)
    ;(first ?? panel)?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        closeRef.current()
      }
      if (e.key === 'Tab' && panel) {
        const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(visible)
        if (!items.length) return
        const a = items[0]
        const b = items[items.length - 1]
        if (e.shiftKey && document.activeElement === a) {
          e.preventDefault()
          b.focus()
        } else if (!e.shiftKey && document.activeElement === b) {
          e.preventDefault()
          a.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
      prev?.focus?.()
    }
  }, [open])
  return panelRef
}

function CloseButton({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      onClick={onClose}
      aria-label={t('common.close')}
      className="inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-surface-2 hover:text-ink"
    >
      <X className="size-5" aria-hidden />
    </button>
  )
}

type DialogProps = {
  open: boolean
  onClose: () => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  size?: 'sm' | 'md' | 'lg'
  className?: string
}

export function Dialog({ open, onClose, title, description, children, footer, size = 'md', className }: DialogProps) {
  const panelRef = useModal(open, onClose)
  const titleId = useId()
  const descId = useId()
  if (!open) return null
  const width = size === 'sm' ? 'max-w-sm' : size === 'lg' ? 'max-w-3xl' : 'max-w-lg'
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4">
      <div className="absolute inset-0 animate-fade-in bg-overlay" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        tabIndex={-1}
        className={cn(
          'relative flex max-h-[90vh] w-full animate-slide-up flex-col rounded-t-2xl border border-line bg-surface shadow-pop sm:rounded-2xl',
          width,
          className,
        )}
      >
        <div className="flex items-start gap-3 px-5 pt-4">
          <div className="min-w-0 flex-1 pt-2">
            <h2 id={titleId} className="text-lg font-semibold">
              {title}
            </h2>
            {description && (
              <p id={descId} className="mt-1 text-sm text-muted">
                {description}
              </p>
            )}
          </div>
          <CloseButton onClose={onClose} />
        </div>
        <div className="overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  )
}

type DrawerProps = {
  open: boolean
  onClose: () => void
  title: ReactNode
  side?: 'right' | 'left' | 'bottom'
  width?: string
  children?: ReactNode
  footer?: ReactNode
  className?: string
  focusableBody?: boolean
}

export function Drawer({
  open,
  onClose,
  title,
  side = 'right',
  width = '28rem',
  children,
  footer,
  className,
  focusableBody,
}: DrawerProps) {
  const panelRef = useModal(open, onClose)
  const titleId = useId()
  if (!open) return null
  // Side drawers start below the fixed SIMULATED DATA ribbon (z-70), so their title and close button stay visible.
  const below = 'top-[var(--mr-ribbon-h)] h-[calc(100%_-_var(--mr-ribbon-h))]'
  const pos =
    side === 'left'
      ? `left-0 ${below} animate-slide-in-left border-r`
      : side === 'bottom'
        ? 'bottom-0 left-0 max-h-[85vh] w-full animate-slide-up rounded-t-2xl border-t'
        : `right-0 ${below} animate-slide-in-right border-l`
  return createPortal(
    <div className="fixed inset-0 z-50">
      <div className="absolute inset-0 animate-fade-in bg-overlay" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={side === 'bottom' ? undefined : { width: `min(${width}, 100vw)` }}
        className={cn('absolute flex flex-col border-line bg-surface shadow-pop', pos, className)}
      >
        <div className="flex items-center gap-3 border-b border-line px-4 py-2">
          <h2 id={titleId} className="min-w-0 flex-1 truncate text-base font-semibold">
            {title}
          </h2>
          <CloseButton onClose={onClose} />
        </div>
        {focusableBody ? (
          // A scrolling body with no focusable content is a keyboard-scroll target (WCAG 2.1.1).
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- keyboard-scroll target (WCAG 2.1.1)
          <div className="min-h-0 flex-1 overflow-y-auto" tabIndex={0} role="region" aria-labelledby={titleId}>
            {children}
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        )}
        {footer && <div className="flex flex-wrap justify-end gap-2 border-t border-line px-4 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  )
}
