// Procurement Planner: budget slider (default params.default_budget_inr from GET /settings) driving
// GET /procurement/suggestions?budget_inr=; totals (required / funded / unfunded); suggestions sortable and grouped by
// VED or ABC; row selection -> "Create PO" (POST /procurement/po) -> PO dialog with PDF; list of existing POs.
// Every number comes from the API; the page only formats them.
// Sections enter with the shared stagger; the three totals are neutral KPI cards (no risk colour for
// money) that remember their values between visits; the suggestion row whose Why drawer is open, and the PO whose
// dialog is open, are marked as selected.
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { CircleDollarSign, FileText, Lock, PiggyBank, RotateCcw, ShoppingCart, Wallet } from 'lucide-react'
import { useCreatePurchaseOrder, useFacilities, useProcurementSuggestions, useSettings } from '@/api/hooks'
import type { ProcurementItem, PurchaseOrderOut } from '@/api/types'
import { MedicineName } from '@/components/EntityName'
import { KpiCard } from '@/components/KpiCard'
import { PageHeader } from '@/components/PageHeader'
import { SectionCard } from '@/components/SectionCard'
import { WhyPanel } from '@/components/WhyPanel'
import { PoDialog, PurchaseOrderList } from '@/components/procurement/PurchaseOrders'
import { SuggestionTable, type GroupBy } from '@/components/procurement/SuggestionTable'
import { useDebouncedValue } from '@/components/studio/shared'
import { Button } from '@/components/ui/button'
import { Drawer } from '@/components/ui/dialog'
import { Input, Label } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Slider } from '@/components/ui/slider'
import { toast } from '@/components/ui/toast'
import { formatINR, formatNumber } from '@/lib/format'
import { useCan } from '@/stores/auth'
import '@/components/studio/i18n'

/** Round up to a "nice" slider bound (1, 2 or 5 x 10^n). */
function niceCeil(n: number): number {
  if (!(n > 0)) return 100_000
  const p = Math.pow(10, Math.floor(Math.log10(n)))
  const m = n / p
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p
}

export default function Procurement() {
  const { t } = useTranslation()
  const canManage = useCan('procurement:manage')
  const settings = useSettings()
  const facilities = useFacilities()
  const defaultBudget = settings.data?.params?.default_budget_inr
  const [budget, setBudget] = useState<number | null>(null)
  // ?facility_id=N (from Command Centre "Draft PO" / briefing links) pre-selects the facility filter.
  const [params] = useSearchParams()
  const [facilityId, setFacilityId] = useState<number | undefined>(() => {
    const n = Number(params.get('facility_id'))
    return Number.isInteger(n) && n > 0 ? n : undefined
  })
  const [groupBy, setGroupBy] = useState<GroupBy>('ved')
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [po, setPo] = useState<PurchaseOrderOut | null>(null)
  const [why, setWhy] = useState<ProcurementItem | null>(null)

  const effectiveBudget = budget ?? defaultBudget
  const debouncedBudget = useDebouncedValue(effectiveBudget, 300)
  // Untouched slider: use the settings default at once; while dragging: the debounced value.
  const queryBudget = budget === null ? defaultBudget : debouncedBudget
  const sugg = useProcurementSuggestions(
    { budget_inr: queryBudget, facility_id: facilityId },
    { enabled: !settings.isLoading },
  )
  const createPo = useCreatePurchaseOrder()
  const data = sugg.data
  const sliderValue = effectiveBudget ?? data?.budget_inr ?? 0
  const sliderMax = niceCeil(Math.max((defaultBudget ?? data?.budget_inr ?? 0) * 2, data?.total_required_inr ?? 0))
  const step = Math.max(1000, sliderMax / 200)

  const selectable = useMemo(
    () => new Set((data?.items ?? []).filter((i) => i.status !== 'IN_PO').map((i) => i.id)),
    [data],
  )
  const selectedIds = [...selected].filter((id) => selectable.has(id))
  const fundedIds = (data?.items ?? []).filter((i) => i.budget_ok && i.status !== 'IN_PO').map((i) => i.id)

  const toggle = (id: number) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const submitPo = async () => {
    if (!selectedIds.length) return
    try {
      const out = await createPo.mutateAsync({ suggestion_ids: selectedIds, budget_inr: effectiveBudget })
      toast.success(t('wf.procurement.poCreated', { number: out.po_number }))
      setSelected(new Set())
      setPo(out)
    } catch (e) {
      toast.error(e)
    }
  }

  const fundedPct = data && data.total_required_inr > 0 ? Math.min(1, data.funded_inr / data.total_required_inr) : 0
  const totalsLoading = !data && (sugg.isLoading || settings.isLoading)

  return (
    <div className="mr-stagger">
      <PageHeader title={t('nav.procurement')} icon={ShoppingCart} description={t('wf.procurement.description')} />

      <div className="mb-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <SectionCard
          title={t('wf.procurement.budget')}
          icon={Wallet}
          description={t('wf.procurement.budgetHint')}
          bodyClassName="space-y-3"
        >
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-0 flex-1">
              <Label htmlFor="po-budget">{t('wf.procurement.budget')} (INR)</Label>
              <Input
                id="po-budget"
                type="number"
                inputMode="numeric"
                min={0}
                step={step}
                value={Math.round(sliderValue)}
                onChange={(e) => {
                  const n = Number(e.target.value)
                  if (Number.isFinite(n) && n >= 0) setBudget(n)
                }}
                className="tabular-nums"
              />
            </div>
            <Button
              variant="ghost"
              onClick={() => setBudget(null)}
              disabled={budget === null || defaultBudget === undefined}
              title={t('wf.procurement.reset')}
            >
              <RotateCcw className="size-4" aria-hidden />
              {t('wf.procurement.reset')}
            </Button>
          </div>
          <Slider
            value={Math.min(sliderValue, sliderMax)}
            min={0}
            max={sliderMax}
            step={step}
            onValueChange={setBudget}
            label={t('wf.procurement.budget')}
            valueText={formatINR(sliderValue)}
          />
          <div className="flex justify-between text-xs text-subtle tabular-nums">
            <span>{formatINR(0)}</span>
            <span className="font-semibold text-ink">{formatINR(sliderValue)}</span>
            <span>{formatINR(sliderMax, { compact: true })}</span>
          </div>
          {data && (
            <div>
              <div
                className="h-2.5 w-full overflow-hidden rounded-full bg-surface-2"
                role="img"
                aria-label={`${t('wf.procurement.funded')} ${formatINR(data.funded_inr)} / ${t('wf.procurement.required')} ${formatINR(data.total_required_inr)}`}
              >
                <div
                  className="h-full rounded-full bg-brand transition-[width] duration-200 ease-out"
                  style={{ width: `${fundedPct * 100}%` }}
                />
              </div>
            </div>
          )}
        </SectionCard>

        <div className="grid gap-3 sm:grid-cols-3">
          <KpiCard
            label={t('wf.procurement.required')}
            value={data?.total_required_inr}
            format={(n) => formatINR(n, { compact: true })}
            icon={CircleDollarSign}
            loading={totalsLoading}
            memoryKey="procurement.required"
          />
          <KpiCard
            label={t('wf.procurement.funded')}
            value={data?.funded_inr}
            format={(n) => formatINR(n, { compact: true })}
            icon={PiggyBank}
            loading={totalsLoading}
            memoryKey="procurement.funded"
          />
          <KpiCard
            label={t('wf.procurement.unfunded')}
            value={data?.unfunded_inr}
            format={(n) => formatINR(n, { compact: true })}
            icon={Wallet}
            loading={totalsLoading}
            memoryKey="procurement.unfunded"
          />
        </div>
      </div>

      <SectionCard
        title={t('wf.procurement.suggestions')}
        icon={ShoppingCart}
        description={data ? `${formatNumber(data.items.length)} · ${t('common.simulation')}` : undefined}
        className="mb-4"
        bodyClassName="p-0"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label={t('wf.procurement.facility')}
              value={facilityId ?? ''}
              onChange={(e) => setFacilityId(e.target.value ? Number(e.target.value) : undefined)}
              placeholder={t('wf.procurement.allFacilities')}
              options={(facilities.data ?? []).map((f) => ({
                value: f.id,
                label: f.label ? `${f.label} · ${f.name}` : f.name,
              }))}
              className="w-52"
            />
            <Select
              aria-label={t('wf.procurement.groupBy')}
              value={groupBy}
              onChange={(e) => setGroupBy(e.target.value as GroupBy)}
              options={[
                { value: 'ved', label: `${t('wf.procurement.groupBy')}: ${t('wf.procurement.groupVed')}` },
                { value: 'abc', label: `${t('wf.procurement.groupBy')}: ${t('wf.procurement.groupAbc')}` },
                { value: 'none', label: t('wf.procurement.groupNone') },
              ]}
              className="w-52"
            />
          </div>
        }
      >
        {canManage ? (
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
            <span className="text-sm text-muted" aria-live="polite">
              {t('wf.procurement.selected', { count: selectedIds.length })}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setSelected(new Set(fundedIds))}
              disabled={!fundedIds.length}
            >
              {t('wf.procurement.selectFunded')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())} disabled={!selectedIds.length}>
              {t('wf.procurement.clear')}
            </Button>
            <Button className="ml-auto" onClick={submitPo} disabled={!selectedIds.length} loading={createPo.isPending}>
              <FileText className="size-4" aria-hidden />
              {t('wf.procurement.createPo')}
            </Button>
          </div>
        ) : (
          <p className="flex items-center gap-2 border-b border-line px-4 py-2.5 text-sm text-muted">
            <Lock className="size-4" aria-hidden />
            {t('wf.procurement.readOnly')}
          </p>
        )}
        <div
          className={
            sugg.isPlaceholderData ? 'opacity-70 transition-opacity duration-150' : 'transition-opacity duration-150'
          }
        >
          <SuggestionTable
            items={data?.items}
            loading={sugg.isLoading || settings.isLoading}
            error={sugg.error}
            onRetry={() => sugg.refetch()}
            groupBy={groupBy}
            selectable={canManage}
            selected={selected}
            onToggle={toggle}
            onRowClick={setWhy}
            selectedId={why?.id}
          />
        </div>
      </SectionCard>

      <SectionCard title={t('wf.procurement.pos')} icon={FileText} bodyClassName="p-0">
        <PurchaseOrderList onOpen={setPo} selectedId={po?.id} />
      </SectionCard>

      <PoDialog po={po} onClose={() => setPo(null)} />
      <Drawer open={!!why} onClose={() => setWhy(null)} title={t('wf.procurement.why')}>
        {why && (
          <div className="space-y-3 p-4">
            <MedicineName medicine={why.medicine} facilityId={why.facility.id} showMeta className="font-semibold" />
            <p className="text-xs text-muted">
              {why.facility.name} ·{' '}
              {t('wf.procurement.reorder', {
                rop: formatNumber(why.reorder_point),
                max: formatNumber(why.max_level),
                ss: formatNumber(why.safety_stock),
              })}{' '}
              · {t('wf.procurement.lead', { days: formatNumber(why.lead_time_days) })}
            </p>
            <WhyPanel subject_type="suggestion" subject_id={why.id} />
          </div>
        )}
      </Drawer>
    </div>
  )
}
