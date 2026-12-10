// Toast: tiny zustand store + <Toaster/> (mounted once in the providers).
// Usage: toast({ title: 'Transfer approved', description?, tone?: 'success'|'error'|'info', action?: {label, onClick},
//               actions?: {label, onClick}[] (max 2; shown after `action`) })
//        toast.success('Saved') / toast.error(err) (accepts an Error/ApiError) / toast.info('...')
// Auto-dismiss pauses while the toast is hovered or holds focus (WCAG 2.2.1) and restarts with the full time after.
// Action buttons and the 'Dismiss' button are 44 px targets.
import { useEffect, useRef } from 'react'
import { create } from 'zustand'
import { useTranslation } from 'react-i18next'
import { CircleCheck, CircleX, Info, X } from 'lucide-react'
import { errorMessage } from '@/api/client'
import i18n from '@/i18n'
import { cn } from '@/lib/utils'

export type ToastTone = 'success' | 'error' | 'info'
export type ToastInput = {
  title: string
  description?: string
  tone?: ToastTone
  durationMs?: number
  action?: ToastAction
  /** Up to two actions (more are ignored). */
  actions?: ToastAction[]
}
export type ToastAction = { label: string; onClick: () => void }
type ToastItem = ToastInput & { id: number }

type ToastState = { toasts: ToastItem[]; push: (t: ToastInput) => number; dismiss: (id: number) => void }

let nextId = 1
export const useToasts = create<ToastState>()((set, get) => ({
  toasts: [],
  push: (t) => {
    const id = nextId++
    set({ toasts: [...get().toasts, { ...t, id }].slice(-4) })
    return id
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((x) => x.id !== id) }),
}))

export function toast(t: ToastInput) {
  return useToasts.getState().push(t)
}
toast.success = (title: string, description?: string) => toast({ title, description, tone: 'success' })
toast.info = (title: string, description?: string) => toast({ title, description, tone: 'info' })
toast.error = (err: unknown, title = i18n.t('common.error')) =>
  toast({ title, description: typeof err === 'string' ? err : errorMessage(err), tone: 'error' })

const icons = { success: CircleCheck, error: CircleX, info: Info }
const iconTone = { success: 'text-low', error: 'text-critical', info: 'text-brand' }

function toastDuration(t: ToastInput): number {
  return t.durationMs ?? (t.tone === 'error' ? 7000 : t.action || t.actions?.length ? 7000 : 4500)
}

/** One toast. Its timer runs only while it is neither hovered nor focused. */
function ToastCard({ t, dismiss }: { t: ToastItem; dismiss: (id: number) => void }) {
  const { t: translate } = useTranslation()
  const hover = useRef(false)
  const focus = useRef(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const ms = toastDuration(t)
  const clear = () => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
  }
  const arm = () => {
    clear()
    if (ms > 0 && !hover.current && !focus.current) timer.current = setTimeout(() => dismiss(t.id), ms)
  }
  useEffect(() => {
    arm()
    return clear
    // eslint-disable-next-line react-hooks/exhaustive-deps -- arm once per toast (`arm` is rebuilt each render); hover and focus re-arm it
  }, [t.id])
  const tone = t.tone ?? 'info'
  const Icon = icons[tone]
  const actions = [...(t.action ? [t.action] : []), ...(t.actions ?? []).slice(0, 2)]
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      onMouseEnter={() => {
        hover.current = true
        clear()
      }}
      onMouseLeave={() => {
        hover.current = false
        arm()
      }}
      onFocus={() => {
        focus.current = true
        clear()
      }}
      onBlur={(e) => {
        if (e.currentTarget.contains(e.relatedTarget as Node | null)) return
        focus.current = false
        arm()
      }}
      className="pointer-events-auto flex w-full animate-slide-up items-start gap-3 rounded-xl border border-line bg-surface p-3 shadow-pop"
    >
      <Icon className={cn('mt-0.5 size-5 shrink-0', iconTone[tone])} aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold">{t.title}</p>
        {t.description && <p className="mt-0.5 text-sm break-words text-muted">{t.description}</p>}
        {actions.length > 0 && (
          <div className="-ml-3 mt-1 flex flex-wrap gap-1">
            {actions.map((a, i) => (
              <button
                key={i}
                type="button"
                className="inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-semibold text-brand-ink hover:bg-surface-2"
                onClick={() => {
                  a.onClick()
                  dismiss(t.id)
                }}
              >
                {a.label}
              </button>
            ))}
          </div>
        )}
      </div>
      <button
        type="button"
        onClick={() => dismiss(t.id)}
        aria-label={translate('common.dismiss')}
        className="-my-2 -mr-2 inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-subtle hover:bg-surface-2 hover:text-ink"
      >
        <X className="size-4" aria-hidden />
      </button>
    </div>
  )
}

export function Toaster() {
  const { toasts, dismiss } = useToasts()
  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      className="pointer-events-none fixed right-0 bottom-0 z-[60] flex w-full flex-col items-end gap-2 p-4 sm:max-w-sm"
    >
      {toasts.map((t) => (
        <ToastCard key={t.id} t={t} dismiss={dismiss} />
      ))}
    </div>
  )
}
