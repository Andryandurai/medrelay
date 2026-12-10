// Popover: click-to-open floating panel anchored to a trigger (menus, alert list).
// Props: trigger: (props, open) => node (spread props onto your <button>), children: (close) => node | node,
// align? (start|end), className (panel), label (aria-label of the panel).
// Closes on outside click, Escape (focus returns to trigger) and route change by the caller.
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export type PopoverTriggerProps = {
  'aria-expanded': boolean
  'aria-controls': string
  'aria-haspopup': 'dialog'
  onClick: () => void
}

export function Popover({
  trigger,
  children,
  align = 'end',
  className,
  label,
}: {
  trigger: (props: PopoverTriggerProps, open: boolean) => ReactNode
  children: ReactNode | ((close: () => void) => ReactNode)
  align?: 'start' | 'end'
  className?: string
  label: string
}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const id = useId()
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        rootRef.current?.querySelector<HTMLElement>('[aria-haspopup]')?.focus()
      }
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  const close = () => setOpen(false)
  return (
    <div ref={rootRef} className="relative">
      {trigger(
        {
          'aria-expanded': open,
          'aria-controls': id,
          'aria-haspopup': 'dialog',
          onClick: () => setOpen((o) => !o),
        },
        open,
      )}
      {open && (
        <div
          id={id}
          role="dialog"
          aria-label={label}
          className={cn(
            'absolute top-full z-40 mt-2 animate-fade-in rounded-xl border border-line bg-surface shadow-pop',
            align === 'end' ? 'right-0' : 'left-0',
            className,
          )}
        >
          {typeof children === 'function' ? children(close) : children}
        </div>
      )}
    </div>
  )
}
