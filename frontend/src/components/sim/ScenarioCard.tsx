// ScenarioCard: one simulation scenario (from /sim/state.scenarios) with an accessible on/off switch.
// Props: scenario ({key, name, description, active}), disabled? (no sim:control), pending? (this toggle is saving),
// onToggle(next: boolean).
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import {
  CloudRain,
  FlaskConical,
  Thermometer,
  ThermometerSnowflake,
  Truck,
  WifiOff,
  type LucideIcon,
} from 'lucide-react'
import type { Scenario } from '@/api/types'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'

const icons: Record<string, LucideIcon> = {
  fever_outbreak: Thermometer,
  supplier_delay: Truck,
  flood: CloudRain,
  cold_chain_failure: ThermometerSnowflake,
  data_gap: WifiOff,
}

export function ScenarioCard({
  scenario,
  disabled,
  pending,
  onToggle,
}: {
  scenario: Scenario
  disabled?: boolean
  pending?: boolean
  onToggle: (next: boolean) => void
}) {
  const { t } = useTranslation()
  const Icon = icons[scenario.key] ?? FlaskConical
  const labelId = useId()
  const descId = useId()
  const on = scenario.active
  return (
    <div
      className={cn(
        'flex flex-col gap-3 rounded-xl border p-4 transition-colors duration-200 ease-out',
        on ? 'border-brand/60 bg-brand-soft/40' : 'border-line bg-surface',
      )}
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            'inline-flex size-10 shrink-0 items-center justify-center rounded-lg',
            on ? 'bg-brand text-brand-fg' : 'bg-surface-2 text-muted',
          )}
        >
          <Icon className="size-5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p id={labelId} className="font-semibold">
            {scenario.name}
          </p>
          <p id={descId} className="mt-0.5 text-sm text-muted">
            {scenario.description}
          </p>
        </div>
      </div>
      <div className="mt-auto flex items-center justify-between gap-2">
        <span className={cn('text-xs font-semibold tracking-wide uppercase', on ? 'text-brand-ink' : 'text-subtle')}>
          {on ? t('sim.on') : t('sim.off')}
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          aria-labelledby={labelId}
          aria-describedby={descId}
          disabled={disabled || pending}
          onClick={() => onToggle(!on)}
          className="inline-flex min-h-11 min-w-14 items-center justify-center rounded-full disabled:cursor-not-allowed disabled:opacity-50"
        >
          <span
            aria-hidden
            className={cn(
              'relative inline-flex h-7 w-12 items-center rounded-full transition-colors duration-200 ease-out',
              on ? 'bg-brand' : 'bg-line-strong',
            )}
          >
            <span
              className={cn(
                'absolute left-0.5 inline-flex size-6 items-center justify-center rounded-full bg-white shadow-card transition-transform duration-200 ease-out',
                on && 'translate-x-5',
              )}
            >
              {pending && <Spinner size={12} className="text-brand" />}
            </span>
          </span>
        </button>
      </div>
    </div>
  )
}
