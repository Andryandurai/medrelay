// Select: styled native <select> (accessible and phone-friendly).
// Props: options?: {value, label}[] (or pass <option> children), placeholder?, plus native select props.
import type { ComponentProps } from 'react'
import { ChevronDown } from 'lucide-react'
import { cn } from '@/lib/utils'

export type SelectOption = { value: string | number; label: string; disabled?: boolean }

export function Select({
  options,
  placeholder,
  className,
  children,
  ...rest
}: ComponentProps<'select'> & { options?: SelectOption[]; placeholder?: string }) {
  return (
    <div className={cn('relative inline-flex w-full', className)}>
      <select
        className="min-h-11 w-full appearance-none rounded-lg border border-field bg-surface py-2 pr-9 pl-3 text-sm text-ink transition-colors duration-150 focus-visible:border-brand disabled:opacity-60"
        {...rest}
      >
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options?.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
        {children}
      </select>
      <ChevronDown
        aria-hidden
        className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-subtle"
      />
    </div>
  )
}
