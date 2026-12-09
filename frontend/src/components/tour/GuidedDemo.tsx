// GuidedDemo: the docked, restartable 8-step judge tour (plan 8.4, UI-POLISH A4). Mounted once in AppShell.
// Renders nothing unless useTour().active (it never auto-starts). On each step it navigates to the step's page,
// waits (MutationObserver, 4 s max) for [data-tour="<target>"], scrolls it to the centre (no smooth scroll under
// reduced motion) and marks it with the data-tour-active attribute (teal outline, index.css). There is no overlay
// and nothing blocks the page, so a judge can press the real Approve button.
// Panel: fixed bottom-left above the sidebar edge, role="dialog" aria-modal="false"; the title is focused on every
// step; Esc (focus inside) ends the tour and returns focus to the top-bar Help button (#mr-help-button).
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowRight, X } from 'lucide-react'
import { useTour, TOUR_STEP_COUNT } from '@/stores/tour'
import { useUi } from '@/stores/ui'
import { cn, prefersReducedMotion } from '@/lib/utils'
import { Button } from '../ui/button'
import { resolveTourCtx, TOUR_STEPS, type TourCtx } from './steps'

const WAIT_MS = 4000

function findTarget(id: string): HTMLElement | null {
  return document.querySelector<HTMLElement>(`[data-tour="${id}"]`)
}

function clearActive() {
  document.querySelectorAll('[data-tour-active]').forEach((el) => el.removeAttribute('data-tour-active'))
}

/** Waits for the first of `ids` to appear (MutationObserver), up to WAIT_MS. */
function waitForTarget(ids: string[], signal: { cancelled: boolean }): Promise<HTMLElement | null> {
  const now = () => ids.map(findTarget).find(Boolean) ?? null
  const found = now()
  if (found) return Promise.resolve(found)
  return new Promise((resolve) => {
    const obs = new MutationObserver(() => {
      const el = now()
      if (el || signal.cancelled) {
        obs.disconnect()
        clearTimeout(timer)
        resolve(signal.cancelled ? null : el)
      }
    })
    const timer = setTimeout(() => {
      obs.disconnect()
      // The primary target may be missing for this role; settle for the fallback if it is there.
      resolve(signal.cancelled ? null : now())
    }, WAIT_MS)
    obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-tour'] })
  })
}

export function GuidedDemo() {
  const active = useTour((s) => s.active)
  return active ? <TourRunner /> : null
}

function TourRunner() {
  const { t } = useTranslation()
  const { step, next, prev, stop } = useTour()
  const collapsed = useUi((s) => s.sidebarCollapsed)
  const navigate = useNavigate()
  const loc = useLocation()
  const locRef = useRef(loc)
  locRef.current = loc
  const qc = useQueryClient()
  const [ctx, setCtx] = useState<TourCtx | null>(null)
  const [missing, setMissing] = useState(false)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const s = TOUR_STEPS[Math.min(step, TOUR_STEPS.length - 1)]
  const last = step >= TOUR_STEP_COUNT - 1

  // Resolve Facility A, Medicine X and the B -> A proposal once per run (shared cache).
  useEffect(() => {
    let off = false
    resolveTourCtx(qc).then((c) => {
      if (!off) setCtx(c)
    })
    return () => {
      off = true
    }
  }, [qc])

  // Navigate, wait for the target, centre it and mark it.
  useEffect(() => {
    if (!ctx) return
    const signal = { cancelled: false }
    clearActive()
    setMissing(false)
    const route = s.route(ctx)
    const here = locRef.current.pathname + locRef.current.search
    if (here !== route) navigate(route)
    const lacks = (s.needs ?? []).some((k) => ctx[k] == null)
    if (lacks) {
      setMissing(true)
      return
    }
    void waitForTarget([s.target, ...(s.fallback ? [s.fallback] : [])], signal).then((el) => {
      if (signal.cancelled) return
      if (!el) {
        setMissing(true)
        return
      }
      el.scrollIntoView?.({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
      el.setAttribute('data-tour-active', '')
    })
    return () => {
      signal.cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, ctx])

  // Focus the title on every step (no scroll: the panel is fixed).
  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true })
  }, [step])

  // Leaving the tour removes the highlight.
  useEffect(() => clearActive, [])

  const end = () => {
    clearActive()
    stop()
    document.getElementById('mr-help-button')?.focus()
  }

  return (
    <div
      role="dialog"
      aria-modal="false"
      aria-labelledby="mr-tour-title"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          end()
        }
      }}
      className={cn(
        'fixed bottom-4 left-4 z-[45] w-[min(24rem,calc(100vw-2rem))] animate-slide-up rounded-xl border border-line-strong bg-surface p-4 shadow-pop',
        collapsed ? 'lg:left-[5.5rem]' : 'lg:left-[16rem]',
      )}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold tracking-wider text-subtle uppercase">
            {t('tour.eyebrow', { n: step + 1, total: TOUR_STEP_COUNT })}
          </p>
          <ol className="mt-2 flex items-center gap-1.5" aria-hidden>
            {TOUR_STEPS.map((_, i) => (
              <li
                key={i}
                className={cn(
                  'size-1.5 rounded-full',
                  i < step && 'bg-brand',
                  i === step && 'bg-brand ring-2 ring-brand/30',
                  i > step && 'bg-line-strong',
                )}
              />
            ))}
          </ol>
        </div>
        <button
          type="button"
          onClick={end}
          aria-label={t('tour.end')}
          className="-mt-2 -mr-2 inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-subtle hover:bg-surface-2 hover:text-ink"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
      <h2 id="mr-tour-title" ref={titleRef} tabIndex={-1} className="mt-3 text-base font-semibold outline-none">
        {t(s.titleKey)}
      </h2>
      <p className="mt-1 text-sm leading-6 text-muted">{t(s.bodyKey)}</p>
      {missing && <p className="mt-2 text-xs text-subtle">{t('tour.noTarget')}</p>}
      <div className="mt-4 flex items-center justify-between gap-2">
        <Button variant="ghost" onClick={prev} disabled={step === 0}>
          {t('tour.back')}
        </Button>
        {last ? (
          <Button
            onClick={() => {
              clearActive()
              navigate('/impact')
              stop()
            }}
          >
            {t('tour.finish')}
            <ArrowRight className="size-4" aria-hidden />
          </Button>
        ) : (
          <Button onClick={next}>
            {t('tour.next')}
            <ArrowRight className="size-4" aria-hidden />
          </Button>
        )}
      </div>
    </div>
  )
}
