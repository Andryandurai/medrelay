// Tabs: accessible tablist with arrow-key navigation.
// Props: tabs: {value, label, count?}[], value, onValueChange(value), ariaLabel, className.
// Render the active panel yourself below (wrap it in <TabPanel value=... active=...>).
import { useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export type TabItem = { value: string; label: ReactNode; count?: number }

export function Tabs({
  tabs,
  value,
  onValueChange,
  ariaLabel,
  className,
  idPrefix = 'tab',
}: {
  tabs: TabItem[]
  value: string
  onValueChange: (v: string) => void
  ariaLabel: string
  className?: string
  idPrefix?: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const onKey = (e: KeyboardEvent, i: number) => {
    let next = -1
    if (e.key === 'ArrowRight') next = (i + 1) % tabs.length
    if (e.key === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length
    if (e.key === 'Home') next = 0
    if (e.key === 'End') next = tabs.length - 1
    if (next >= 0) {
      e.preventDefault()
      onValueChange(tabs[next].value)
      refs.current[next]?.focus()
    }
  }
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn('relative flex gap-1 overflow-x-auto border-b border-line', className)}
    >
      {tabs.map((t, i) => {
        const active = t.value === value
        return (
          <button
            key={t.value}
            ref={(el) => {
              refs.current[i] = el
            }}
            role="tab"
            id={`${idPrefix}-${t.value}`}
            aria-selected={active}
            aria-controls={`${idPrefix}-panel-${t.value}`}
            tabIndex={active ? 0 : -1}
            onClick={() => onValueChange(t.value)}
            onKeyDown={(e) => onKey(e, i)}
            className={cn(
              '-mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium whitespace-nowrap transition-colors duration-150',
              active ? 'border-brand text-brand-ink' : 'border-transparent text-muted hover:text-ink',
            )}
          >
            {t.label}
            {t.count !== undefined && (
              <span className="rounded-full bg-surface-2 px-1.5 text-xs tabular-nums text-muted">{t.count}</span>
            )}
          </button>
        )
      })}
    </div>
  )
}

export function TabPanel({
  value,
  idPrefix = 'tab',
  children,
  className,
}: {
  value: string
  idPrefix?: string
  children: ReactNode
  className?: string
}) {
  return (
    <div
      role="tabpanel"
      id={`${idPrefix}-panel-${value}`}
      aria-labelledby={`${idPrefix}-${value}`}
      className={className}
    >
      {children}
    </div>
  )
}
