// Tooltip: CSS-only, shows on hover AND keyboard focus. Props: content (text), side? (top|bottom),
// align? (center|start|end; use end for triggers near the right edge so it never widens the page), children
// (the trigger; must be focusable for keyboard users), className. The content is linked to a single-element
// trigger via aria-describedby, so it is announced when the trigger takes focus.
import { cloneElement, isValidElement, useId, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

export function Tooltip({
  content,
  side = 'top',
  align = 'center',
  children,
  className,
}: {
  content: ReactNode
  side?: 'top' | 'bottom'
  align?: 'center' | 'start' | 'end'
  children: ReactNode
  className?: string
}) {
  const id = useId()
  const trigger = isValidElement<{ 'aria-describedby'?: string }>(children)
    ? cloneElement(children, {
        'aria-describedby': [children.props['aria-describedby'], id].filter(Boolean).join(' '),
      })
    : children
  return (
    <span className={cn('group/tt relative inline-flex', className)}>
      {trigger}
      <span
        role="tooltip"
        id={id}
        className={cn(
          'pointer-events-none invisible absolute z-50 w-max max-w-64 rounded-md bg-ink px-2 py-1 text-xs font-normal text-canvas opacity-0 shadow-pop transition-opacity duration-150',
          'group-hover/tt:visible group-hover/tt:opacity-100 group-focus-within/tt:visible group-focus-within/tt:opacity-100',
          side === 'top' ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
          align === 'center' ? 'left-1/2 -translate-x-1/2' : align === 'end' ? 'right-0' : 'left-0',
        )}
      >
        {content}
      </span>
    </span>
  )
}
