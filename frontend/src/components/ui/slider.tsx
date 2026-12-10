// Slider: styled native range input. Props: value, min, max, step, onValueChange(n), label (aria-label),
// valueText? (aria-valuetext, e.g. formatted INR), plus native input props.
import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

type Props = Omit<ComponentProps<'input'>, 'type' | 'value' | 'onChange'> & {
  value: number
  min?: number
  max?: number
  step?: number
  onValueChange: (value: number) => void
  label: string
  valueText?: string
}

export function Slider({
  value,
  min = 0,
  max = 100,
  step = 1,
  onValueChange,
  label,
  valueText,
  className,
  ...rest
}: Props) {
  const pct = max > min ? ((value - min) / (max - min)) * 100 : 0
  return (
    <input
      type="range"
      value={value}
      min={min}
      max={max}
      step={step}
      aria-label={label}
      aria-valuetext={valueText}
      onChange={(e) => onValueChange(Number(e.target.value))}
      className={cn('h-11 w-full cursor-pointer appearance-none bg-transparent accent-[var(--mr-brand)]', className)}
      style={{
        background: `linear-gradient(to right, var(--mr-brand) 0 ${pct}%, var(--mr-border-strong) ${pct}% 100%) center / 100% 6px no-repeat`,
      }}
      {...rest}
    />
  )
}
