// Badge: small pill. Props: tone (neutral|brand|critical|high|medium|low|outline), plus span props.
// Use RiskChip (not Badge) for risk levels: it always adds an icon and a text label.
import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

export type BadgeTone = 'neutral' | 'brand' | 'critical' | 'high' | 'medium' | 'low' | 'outline'

const tones: Record<BadgeTone, string> = {
  neutral: 'bg-surface-2 text-muted',
  brand: 'bg-brand-soft text-brand-ink',
  critical: 'bg-critical-soft text-critical-fg',
  high: 'bg-high-soft text-high-fg',
  medium: 'bg-medium-soft text-medium-fg',
  low: 'bg-low-soft text-low-fg',
  outline: 'border border-line-strong text-muted',
}

export function Badge({ tone = 'neutral', className, ...rest }: ComponentProps<'span'> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium leading-5 whitespace-nowrap',
        tones[tone],
        className,
      )}
      {...rest}
    />
  )
}
