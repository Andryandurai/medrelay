// ParamsEditor: engine parameters from GET /settings ({params, defaults}) grouped by area, editable when `canEdit`
// (settings:manage). Saves only the changed fields with PUT /settings; marks values that differ from the defaults
// and offers a per-field "reset to default". Props: canEdit, canRecompute.
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RefreshCw, RotateCcw, Save } from 'lucide-react'
import { useRecompute, useSettings, useUpdateSettings } from '@/api/hooks'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { SkeletonText } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

type Group = 'inventory' | 'forecast' | 'redistribution' | 'workflow' | 'procurement' | 'network' | 'data' | 'other'

/** Stable fallback while /settings loads, so the memos below do not recompute on every render. */
const NO_VALUES: Record<string, number> = {}

const GROUP_ORDER: Group[] = [
  'inventory',
  'forecast',
  'redistribution',
  'workflow',
  'procurement',
  'network',
  'data',
  'other',
]

export function groupOf(key: string): Group {
  if (/^(service_level|z|review_period|facility_lead_time)/.test(key)) return 'inventory'
  if (/^(forecast|backtest|mc_paths)/.test(key)) return 'forecast'
  if (/^(redistribution|max_transfer|min_remaining|max_cold|min_transfer|opt_)/.test(key)) return 'redistribution'
  if (/^(officer|proposal)/.test(key)) return 'workflow'
  if (/budget|procure/.test(key)) return 'procurement'
  if (/^(road|avg_speed)/.test(key)) return 'network'
  if (/stale|fresh/.test(key)) return 'data'
  return 'other'
}

/** "officer_approval_threshold_inr" -> "Officer approval threshold (INR)". */
export function humanize(key: string): string {
  const unit = key.match(/_(inr|km|kmh|days|hours|s|ms)$/)?.[1]
  const base = unit ? key.slice(0, -(unit.length + 1)) : key
  const words = base.replace(/_/g, ' ')
  const label = words.charAt(0).toUpperCase() + words.slice(1)
  const unitLabel: Record<string, string> = {
    inr: 'INR',
    km: 'km',
    kmh: 'km/h',
    days: 'days',
    hours: 'hours',
    s: 's',
    ms: 'ms',
  }
  return unit ? `${label} (${unitLabel[unit]})` : label
}

export function ParamsEditor({ canEdit, canRecompute }: { canEdit: boolean; canRecompute: boolean }) {
  const { t } = useTranslation()
  const q = useSettings()
  const save = useUpdateSettings()
  const recompute = useRecompute()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [savedOnce, setSavedOnce] = useState(false)

  const params = q.data?.params ?? NO_VALUES
  const defaults = q.data?.defaults ?? NO_VALUES
  const keys = useMemo(
    () => Array.from(new Set([...Object.keys(defaults), ...Object.keys(params)])),
    [params, defaults],
  )
  const grouped = useMemo(() => {
    const m = new Map<Group, string[]>()
    for (const k of keys) {
      const g = groupOf(k)
      m.set(g, [...(m.get(g) ?? []), k])
    }
    return GROUP_ORDER.filter((g) => m.has(g)).map((g) => [g, m.get(g)!] as const)
  }, [keys])

  const changes = useMemo(() => {
    const out: Record<string, number> = {}
    for (const [k, v] of Object.entries(draft)) {
      const n = Number(v)
      if (v.trim() !== '' && Number.isFinite(n) && n !== params[k]) out[k] = n
    }
    return out
  }, [draft, params])
  const invalid = Object.entries(draft).some(([, v]) => v.trim() === '' || !Number.isFinite(Number(v)))
  const nChanges = Object.keys(changes).length

  if (q.isLoading) return <SkeletonText lines={8} />
  if (q.isError) return <ErrorState compact error={q.error} onRetry={() => q.refetch()} />

  const onSave = async () => {
    try {
      await save.mutateAsync(changes)
      setDraft({})
      setSavedOnce(true)
      toast.success(t('settings.saved', { count: nChanges }))
    } catch (e) {
      toast.error(e)
    }
  }

  return (
    <div className="space-y-5">
      {!canEdit && (
        <p className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-muted" role="note">
          {t('settings.readOnly')}
        </p>
      )}
      {grouped.map(([group, ks]) => (
        <fieldset key={group} className="min-w-0">
          <legend className="mb-2 text-xs font-semibold tracking-wide text-subtle uppercase">
            {t(`settings.groups.${group}`)}
          </legend>
          <div className="grid grid-cols-1 gap-x-4 gap-y-3 md:grid-cols-2">
            {ks.map((k) => {
              const current = params[k]
              const def = defaults[k]
              const value = draft[k] ?? (current === undefined ? '' : String(current))
              const num = Number(value)
              const bad = value.trim() === '' || !Number.isFinite(num)
              const modified = !bad && def !== undefined && num !== def
              const id = `param-${k}`
              const name = humanize(k)
              return (
                <div key={k} className={cn('rounded-lg border p-3', k in changes ? 'border-brand/60' : 'border-line')}>
                  <div className="flex items-start justify-between gap-2">
                    <label htmlFor={id} className="text-sm font-medium">
                      {name}
                      <span className="block font-mono text-[11px] font-normal text-subtle">{k}</span>
                    </label>
                    {modified && <Badge tone="brand">{t('settings.modified')}</Badge>}
                  </div>
                  <div className="mt-2 flex items-center gap-2">
                    <Input
                      id={id}
                      type="number"
                      inputMode="decimal"
                      step="any"
                      value={value}
                      invalid={bad}
                      disabled={!canEdit || save.isPending}
                      onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))}
                      className="tabular-nums"
                      aria-describedby={`${id}-def`}
                    />
                    {canEdit && modified && def !== undefined && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t('settings.resetDefault', { name })}
                        title={t('settings.resetDefault', { name })}
                        onClick={() => setDraft((d) => ({ ...d, [k]: String(def) }))}
                      >
                        <RotateCcw className="size-4" aria-hidden />
                      </Button>
                    )}
                  </div>
                  <p id={`${id}-def`} className="mt-1 text-xs text-subtle tabular-nums">
                    {bad ? (
                      <span className="text-critical-fg">{t('settings.invalid')}</span>
                    ) : def !== undefined ? (
                      t('settings.default', { value: formatNumber(def, 4) })
                    ) : null}
                  </p>
                </div>
              )
            })}
          </div>
        </fieldset>
      ))}

      {canEdit && (
        <div className="sticky bottom-0 -mx-4 -mb-4 flex flex-wrap items-center justify-between gap-2 border-t border-line bg-surface/95 px-4 py-3 backdrop-blur">
          <p className="text-sm text-muted" aria-live="polite">
            {nChanges > 0
              ? t('settings.unsaved', { count: nChanges })
              : savedOnce && canRecompute
                ? t('settings.recomputeHint')
                : ''}
          </p>
          <div className="flex gap-2">
            {nChanges === 0 && savedOnce && canRecompute && (
              <Button
                variant="outline"
                loading={recompute.isPending}
                onClick={() =>
                  recompute.mutateAsync().then(
                    () => toast.success(t('sim.recomputed', { defaultValue: 'Engines recomputed' })),
                    (e) => toast.error(e),
                  )
                }
              >
                <RefreshCw className="size-4" aria-hidden />
                {t('actions.recompute')}
              </Button>
            )}
            <Button
              variant="outline"
              onClick={() => setDraft({})}
              disabled={Object.keys(draft).length === 0 || save.isPending}
            >
              {t('settings.discard')}
            </Button>
            <Button onClick={() => void onSave()} disabled={nChanges === 0 || invalid} loading={save.isPending}>
              <Save className="size-4" aria-hidden />
              {t('settings.save')}
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
