// Toast: tiny zustand store + <Toaster/> (mounted once in the providers).
// Usage: toast({ title: 'Transfer approved', description?, tone?: 'success'|'error'|'info', action?: {label, onClick} })
//        toast.success('Saved') / toast.error(err) (accepts an Error/ApiError) / toast.info('...')
import { create } from 'zustand'
import { CircleCheck, CircleX, Info, X } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { cn } from '@/lib/utils'

export type ToastTone = 'success' | 'error' | 'info'
export type ToastInput = {
  title: string
  description?: string
  tone?: ToastTone
  durationMs?: number
  action?: { label: string; onClick: () => void }
}
type ToastItem = ToastInput & { id: number }

type ToastState = { toasts: ToastItem[]; push: (t: ToastInput) => number; dismiss: (id: number) => void }

let nextId = 1
export const useToasts = create<ToastState>()((set, get) => ({
  toasts: [],
  push: (t) => {
    const id = nextId++
    set({ toasts: [...get().toasts, { ...t, id }].slice(-4) })
    const ms = t.durationMs ?? (t.tone === 'error' ? 7000 : 4500)
    if (ms > 0) setTimeout(() => get().dismiss(id), ms)
    return id
  },
  dismiss: (id) => set({ toasts: get().toasts.filter((x) => x.id !== id) }),
}))

export function toast(t: ToastInput) {
  return useToasts.getState().push(t)
}
toast.success = (title: string, description?: string) => toast({ title, description, tone: 'success' })
toast.info = (title: string, description?: string) => toast({ title, description, tone: 'info' })
toast.error = (err: unknown, title = 'Something went wrong') =>
  toast({ title, description: typeof err === 'string' ? err : errorMessage(err), tone: 'error' })

const icons = { success: CircleCheck, error: CircleX, info: Info }
const iconTone = { success: 'text-low', error: 'text-critical', info: 'text-brand' }

export function Toaster() {
  const { toasts, dismiss } = useToasts()
  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      className="pointer-events-none fixed right-0 bottom-0 z-[60] flex w-full flex-col items-end gap-2 p-4 sm:max-w-sm"
    >
      {toasts.map((t) => {
        const tone = t.tone ?? 'info'
        const Icon = icons[tone]
        return (
          <div
            key={t.id}
            role={tone === 'error' ? 'alert' : 'status'}
            className="pointer-events-auto flex w-full animate-slide-up items-start gap-3 rounded-xl border border-line bg-surface p-3 shadow-pop"
          >
            <Icon className={cn('mt-0.5 size-5 shrink-0', iconTone[tone])} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">{t.title}</p>
              {t.description && <p className="mt-0.5 text-sm break-words text-muted">{t.description}</p>}
              {t.action && (
                <button
                  type="button"
                  className="mt-1 text-sm font-semibold text-brand-ink hover:underline"
                  onClick={() => {
                    t.action?.onClick()
                    dismiss(t.id)
                  }}
                >
                  {t.action.label}
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => dismiss(t.id)}
              aria-label="Dismiss"
              className="-m-1 inline-flex size-8 items-center justify-center rounded-md text-subtle hover:bg-surface-2 hover:text-ink"
            >
              <X className="size-4" aria-hidden />
            </button>
          </div>
        )
      })}
    </div>
  )
}
