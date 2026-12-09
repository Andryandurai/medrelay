// NextStepCard (Command Centre, UI-POLISH B8): one sentence that tells a facility or read-only user what to do next.
// Shown only for FACILITY-scope users, or users with audit:read but not proposal:approve (Admin and Officer never
// see it: their KPI card and approval queue already serve them). The first matching rule wins; every count and
// value comes from the API:
//   1. transfers DISPATCHED/IN_TRANSIT the user may receive  -> 'Confirm receipt' (/transfers)
//   2. transfers APPROVED the user may dispatch                -> 'Dispatch now' (/transfers)
//   3. FACILITY scope and a CRITICAL risk at their facility     -> 'See why' (/medicine/:f/:m)
//   4. read-only                                                -> 'Open audit log' (/audit)
// Dismissable (X, 'Hide'); remembered per user in sessionStorage `mr-next:{email}`.
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowRight, PackageCheck, Pill, ScrollText, Truck, X, type LucideIcon } from 'lucide-react'
import { useRisks, useTransfers } from '@/api/hooks'
import type { FacilityRef, Proposal } from '@/api/types'
import { buttonClasses } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatDate, formatNumber, unitLabel } from '@/lib/format'
import { cn } from '@/lib/utils'
import { hasPermission, useAuth } from '@/stores/auth'
import './strings'

const facName = (f: FacilityRef) => (f.label ? `${f.label} · ${f.name}` : f.name)
const byEta = (a: Proposal, b: Proposal) => String(a.eta_sim_date ?? '9999').localeCompare(String(b.eta_sim_date ?? '9999')) || a.id - b.id

function storageKey(email: string | undefined) {
  return `mr-next:${email ?? 'anon'}`
}

function readHidden(email: string | undefined): boolean {
  try {
    return sessionStorage.getItem(storageKey(email)) === '1'
  } catch {
    return false
  }
}

type Step = { icon: LucideIcon; title: string; body: ReactNode; cta: string; to: string }

export function NextStepCard({ className }: { className?: string }) {
  const { t, i18n } = useTranslation()
  const user = useAuth((s) => s.user)
  const facilityScope = user?.scope === 'FACILITY'
  const readOnly = hasPermission(user, 'audit:read') && !hasPermission(user, 'proposal:approve')
  const show = !!user && (facilityScope || readOnly)
  const canReceive = show && hasPermission(user, 'transfer:receive')
  const canDispatch = show && hasPermission(user, 'transfer:dispatch')
  const [hidden, setHidden] = useState(() => readHidden(user?.email))

  const inbound = useTransfers('DISPATCHED,IN_TRANSIT', { enabled: canReceive && !hidden })
  const approved = useTransfers('APPROVED', { enabled: canDispatch && !hidden })
  const fid = facilityScope ? (user?.facility_id ?? undefined) : undefined
  const critical = useRisks({ facility_id: fid, level: 'CRITICAL', limit: 1 }, { enabled: show && !!fid && !hidden })

  if (!show || hidden) return null

  const lang = i18n.language
  const toReceive = (inbound.data ?? []).filter((p) => p.allowed_actions.includes('receive')).sort(byEta)
  const toDispatch = (approved.data ?? []).filter((p) => p.allowed_actions.includes('dispatch')).sort(byEta)
  const risk = critical.data?.[0]

  // Wait only for the rule that could win first (the earlier rules must have settled).
  const pending =
    (canReceive && inbound.isLoading) ||
    (!toReceive.length && canDispatch && approved.isLoading) ||
    (!toReceive.length && !toDispatch.length && !!fid && critical.isLoading)
  if (pending) return <Skeleton className={cn('h-[72px] rounded-xl', className)} />

  let step: Step | null = null
  if (toReceive.length) {
    const p = toReceive[0]
    step = {
      icon: PackageCheck,
      title: t('command.next.receiveTitle', { count: toReceive.length }),
      body: t('command.next.receiveBody', {
        medicine: p.medicine.display_name || p.medicine.name,
        from: facName(p.from_facility),
        eta: p.eta_sim_date ? formatDate(p.eta_sim_date, lang) : '—',
      }),
      cta: t('command.next.receiveBtn'),
      to: '/transfers',
    }
  } else if (toDispatch.length) {
    const p = toDispatch[0]
    step = {
      icon: Truck,
      title: t('command.next.dispatchTitle', { count: toDispatch.length }),
      body: t('command.next.dispatchBody', {
        qty: formatNumber(p.qty),
        unit: unitLabel(p.medicine.unit, p.qty),
        medicine: p.medicine.display_name || p.medicine.name,
        to: facName(p.to_facility),
      }),
      cta: t('command.next.dispatchBtn'),
      to: '/transfers',
    }
  } else if (risk) {
    const days = risk.days_of_cover
    step = {
      icon: Pill,
      title: t('command.next.criticalTitle', { medicine: risk.medicine.display_name || risk.medicine.name }),
      body:
        days === null
          ? ''
          : days <= 0
            ? t('command.next.criticalBodyNone')
            : t('command.next.criticalBody', { count: Math.max(1, Math.round(days)) }),
      cta: t('command.next.criticalBtn'),
      to: `/medicine/${risk.facility.id}/${risk.medicine.id}`,
    }
  } else if (readOnly) {
    step = {
      icon: ScrollText,
      title: t('command.next.readonlyTitle'),
      body: t('command.next.readonlyBody'),
      cta: t('command.next.readonlyBtn'),
      to: '/audit',
    }
  }
  if (!step) return null

  const Icon = step.icon
  const hide = () => {
    try {
      sessionStorage.setItem(storageKey(user?.email), '1')
    } catch {
      /* ignore */
    }
    setHidden(true)
  }

  return (
    <section
      aria-label={step.title}
      className={cn(
        'flex animate-slide-up flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border border-line bg-surface p-4 shadow-card sm:flex-nowrap',
        className,
      )}
    >
      <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand-ink">
        <Icon className="size-5" aria-hidden />
      </span>
      {/* min-w keeps the sentence readable on phones: the button row wraps below it instead of squeezing it. */}
      <div className="min-w-[12rem] flex-1">
        <h2 className="text-base font-semibold">{step.title}</h2>
        {step.body && <p className="mt-0.5 text-sm text-muted">{step.body}</p>}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Link to={step.to} className={buttonClasses('primary', 'md', 'min-h-11')}>
          {step.cta}
          <ArrowRight className="size-4" aria-hidden />
        </Link>
        <button
          type="button"
          onClick={hide}
          aria-label={t('command.next.hide')}
          className="inline-flex size-11 items-center justify-center rounded-lg text-subtle hover:bg-surface-2 hover:text-ink"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
    </section>
  )
}
