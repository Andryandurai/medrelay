// Login: brand panel + email/password form + six one-click demo cards (GET /auth/demo-accounts).
// Plan 8.3 "Login: quick demo access". The SIMULATED DATA ribbon is shown here too.
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeftRight, LineChart, LogIn, MessageSquareText } from 'lucide-react'
import { errorMessage, isApiError } from '@/api/client'
import { useDemoAccounts } from '@/api/hooks'
import type { DemoAccount } from '@/api/types'
import { SimulatedRibbon } from '@/components/SimulatedRibbon'
import { BrandIcon } from '@/app/nav'
import { LanguageSwitch, ThemeToggle } from '@/components/layout/TopBar'
import { Button } from '@/components/ui/button'
import { Input, Label } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { demoShortLabel, initials, useAuth } from '@/stores/auth'
import { cn } from '@/lib/utils'

function safeNext(next: string | null): string {
  return next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/login') ? next : '/'
}

const roleTint: Record<string, string> = {
  ADMIN: 'bg-brand text-brand-fg',
  OFFICER: 'bg-brand-soft text-brand-ink',
  PHARMACIST: 'bg-surface-2 text-ink',
  WAREHOUSE: 'bg-surface-2 text-ink',
  AUDITOR: 'bg-surface-2 text-muted',
}

function DemoCard({ acc, busy, disabled, onPick }: { acc: DemoAccount; busy: boolean; disabled: boolean; onPick: () => void }) {
  return (
    <button
      type="button"
      onClick={onPick}
      disabled={disabled || !acc.available}
      aria-busy={busy || undefined}
      className={cn(
        'group flex w-full items-start gap-3 rounded-xl border border-line bg-surface p-4 text-left shadow-card transition-[border-color,transform] duration-150 ease-out',
        'hover:-translate-y-0.5 hover:border-brand/60 disabled:pointer-events-none disabled:opacity-60',
        busy && 'border-brand',
      )}
    >
      <span
        aria-hidden
        className={cn('inline-flex size-11 shrink-0 items-center justify-center rounded-full text-sm font-bold', roleTint[acc.role])}
      >
        {initials(acc.name)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2">
          <span className="font-semibold">{acc.name}</span>
          <span className="rounded-full bg-surface-2 px-2 text-[11px] font-semibold text-muted">{demoShortLabel(acc)}</span>
        </span>
        <span className="block text-xs text-muted">
          {acc.title}
          {acc.facility_name ? ` · ${acc.facility_name}` : ''}
        </span>
        <span className="mt-1.5 block text-sm leading-5 text-ink">{acc.description}</span>
      </span>
      <LogIn
        className={cn('mt-1 size-4 shrink-0 text-subtle transition-colors group-hover:text-brand', busy && 'animate-pulse text-brand')}
        aria-hidden
      />
    </button>
  )
}

export default function Login() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const token = useAuth((s) => s.token)
  const login = useAuth((s) => s.login)
  const switchDemo = useAuth((s) => s.switchDemoAccount)
  const demo = useDemoAccounts()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  if (token) return <Navigate to={next} replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setPending('form')
    try {
      await login(email, password)
      navigate(next, { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPending(null)
    }
  }

  const pick = async (acc: DemoAccount) => {
    setError(null)
    setPending(acc.email)
    try {
      await switchDemo(acc.email)
      navigate(next, { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPending(null)
    }
  }

  const demoOff = demo.isError && isApiError(demo.error) && (demo.error.status === 404 || demo.error.status === 403)
  const bullets = [
    { icon: LineChart, text: t('login.bullets.predict') },
    { icon: ArrowLeftRight, text: t('login.bullets.act') },
    { icon: MessageSquareText, text: t('login.bullets.explain') },
  ]

  return (
    <div className="min-h-dvh bg-canvas pt-[var(--mr-ribbon-h)]">
      <SimulatedRibbon />
      <div className="mx-auto grid min-h-[calc(100dvh-var(--mr-ribbon-h))] max-w-7xl lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        {/* Brand panel */}
        <section className="relative flex flex-col justify-between gap-8 overflow-hidden bg-[#0F766E] p-6 text-white sm:p-10 dark:bg-[#0b3b37]">
          <div
            aria-hidden
            className="pointer-events-none absolute -right-24 -bottom-24 size-96 rounded-full bg-white/5 ring-[3rem] ring-white/5"
          />
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-2">
              <span className="inline-flex size-9 items-center justify-center rounded-lg bg-white text-[#0F766E]">
                <BrandIcon className="size-5" aria-hidden />
              </span>
              <span className="text-lg font-bold tracking-tight">MedRelay</span>
            </span>
          </div>
          <div className="relative">
            <h1 className="text-3xl leading-tight font-semibold tracking-tight sm:text-4xl">{t('app.tagline')}</h1>
            <ul className="mt-6 space-y-3">
              {bullets.map((b) => (
                <li key={b.text} className="flex items-start gap-3 text-sm text-white/90 sm:text-base">
                  <b.icon className="mt-0.5 size-5 shrink-0 text-white" aria-hidden />
                  {b.text}
                </li>
              ))}
            </ul>
          </div>
          <p className="relative text-xs text-white/75">{t('app.simulatedLong')}</p>
        </section>

        {/* Form + demo cards */}
        <section className="flex flex-col gap-8 p-5 sm:p-10">
          <div className="flex items-center justify-end gap-2">
            <LanguageSwitch />
            <ThemeToggle />
          </div>

          <div>
            <h2 className="text-xl font-semibold">{t('login.demoTitle')}</h2>
            <p className="mt-1 text-sm text-muted">{t('login.demoHint')}</p>
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              {demo.isLoading &&
                Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
              {demo.data?.map((acc) => (
                <DemoCard
                  key={acc.email}
                  acc={acc}
                  busy={pending === acc.email}
                  disabled={pending !== null}
                  onPick={() => void pick(acc)}
                />
              ))}
            </div>
            {(demoOff || (demo.data && demo.data.length === 0)) && (
              <p className="mt-3 rounded-lg bg-surface-2 p-3 text-sm text-muted">{t('login.demoOff')}</p>
            )}
            {demo.isError && !demoOff && (
              <p className="mt-3 rounded-lg bg-surface-2 p-3 text-sm text-muted" role="alert">
                {errorMessage(demo.error)}{' '}
                <button type="button" className="font-semibold text-brand-ink underline" onClick={() => demo.refetch()}>
                  {t('common.retry')}
                </button>
              </p>
            )}
          </div>

          <form onSubmit={submit} className="max-w-md space-y-4" noValidate>
            <h2 className="text-lg font-semibold">{t('login.title')}</h2>
            <div>
              <Label htmlFor="email">{t('login.email')}</Label>
              <Input
                id="email"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div>
              <Label htmlFor="password">{t('login.password')}</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {error && (
              <p role="alert" className="rounded-lg bg-critical-soft px-3 py-2 text-sm text-critical-fg">
                <span className="font-semibold">{t('login.failed')}:</span> {error}
              </p>
            )}
            <Button type="submit" loading={pending === 'form'} disabled={!email || !password || pending !== null} className="w-full sm:w-auto">
              {t('login.submit')}
            </Button>
          </form>
        </section>
      </div>
    </div>
  )
}
