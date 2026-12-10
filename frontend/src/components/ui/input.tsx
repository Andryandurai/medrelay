// Input, Textarea and Label. Input/Textarea accept native props + `invalid` (red border, aria-invalid).
import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

const field =
  'w-full rounded-lg border border-field bg-surface px-3 text-sm text-ink placeholder:text-subtle ' +
  'transition-colors duration-150 focus-visible:border-brand disabled:opacity-60'

export function Input({ className, invalid, ...rest }: ComponentProps<'input'> & { invalid?: boolean }) {
  return (
    <input
      className={cn(field, 'min-h-11', invalid && 'border-critical', className)}
      aria-invalid={invalid || undefined}
      {...rest}
    />
  )
}

export function Textarea({ className, invalid, ...rest }: ComponentProps<'textarea'> & { invalid?: boolean }) {
  return (
    <textarea
      className={cn(field, 'min-h-20 py-2', invalid && 'border-critical', className)}
      aria-invalid={invalid || undefined}
      {...rest}
    />
  )
}

export function Label({ className, ...rest }: ComponentProps<'label'>) {
  // eslint-disable-next-line jsx-a11y/label-has-associated-control -- primitive: callers pass htmlFor or nest the control
  return <label className={cn('mb-1.5 block text-sm font-medium text-ink', className)} {...rest} />
}
