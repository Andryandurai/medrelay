// Login: brand panel + email/password form + six one-click demo cards (GET /auth/demo-accounts).
// Quick demo access. The SIMULATED DATA ribbon is shown here too.
// Full-bleed sticky brand panel (bg-brand-deep) with the one-shot RelayMotif and a live strip from
// public GET /health (online, simulated date, explanation mode, version); a judge panel ('Start guided demo' signs in
// as the ADMIN demo account, starts the tour and opens the Command Centre; its name never contains an account name);
// demo cards in story order (Admin, Officer, Pharmacist B donor, Pharmacist A receiver, Warehouse, Auditor) with a
// verb pill from demoRoleVerb, the Admin card marked 'Start here'; an 'Or sign in with email' divider before the form.
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeftRight, ArrowRight, LineChart, LogIn, MessageSquareText, PlayCircle } from 'lucide-react'
import '@/components/login/i18n'
import { errorMessage, isApiError } from '@/api/client'
import { useDemoAccounts, useHealth } from '@/api/hooks'
import type { DemoAccount } from '@/api/types'
import { SimulatedRibbon } from '@/components/SimulatedRibbon'
import { BrandIcon } from '@/app/nav'
import { LanguageSwitch, ThemeToggle } from '@/components/layout/TopBar'
import { RelayMotif } from '@/components/login/RelayMotif'
import { Button } from '@/components/ui/button'
import { Input, Label } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { formatDate } from '@/lib/format'
import { demoRoleVerb, demoShortLabel, initials, useAuth } from '@/stores/auth'
import { useTour } from '@/stores/tour'
import { safeInternalPath } from '@/lib/safePath'
import { cn } from '@/lib/utils'

function safeNext(next: string | null): string {
  const p = safeInternalPath(next)
  return p && !p.startsWith('/login') ? p : '/'
}

const roleTint: Record<string, string> = {
  ADMIN: 'bg-brand text-brand-fg',
  OFFICER: 'bg-brand-soft text-brand-ink',
  PHARMACIST: 'bg-surface-2 text-ink',
  WAREHOUSE: 'bg-surface-2 text-ink',
  AUDITOR: 'bg-surface-2 text-muted',
}

/** Story order: Admin, Officer, Pharmacist B (donor), Pharmacist A (receiver), Warehouse, Auditor, then the rest. */
export function storyRank(acc: Pick<DemoAccount, 'email' | 'role'>): number {
  switch (acc.role) {
    case 'ADMIN':
      return 0
    case 'OFFICER':
      return 1
    case 'PHARMACIST':
      if (/pharmacist[._-]?b/i.test(acc.email)) return 2
      if (/pharmacist[._-]?a/i.test(acc.email)) return 3
      return 4
    case 'WAREHOUSE':
      return 5
    case 'AUDITOR':
      return 6
    default:
      return 7
  }
}

function DemoCard({
  acc,
  busy,
  disabled,
  onPick,
}: {
  acc: DemoAccount
  busy: boolean
  disabled: boolean
  onPick: () => void
}) {
  const { t } = useTranslation()
  const verb = demoRoleVerb(acc)
  const start = acc.role === 'ADMIN'
  return (
    <button
      type="button"
      onClick={onPick}
      disabled={disabled || !acc.available}
      aria-busy={busy || undefined}
      className={cn(
        'group flex w-full items-start gap-3 rounded-xl border border-line bg-surface p-4 text-left shadow-card transition-[border-color,box-shadow,transform] duration-150 ease-out',
        'hover:-translate-y-0.5 hover:border-brand/60 hover:shadow-pop disabled:pointer-events-none disabled:opacity-60',
        start && 'border-brand ring-2 ring-brand/70',
        busy && 'border-brand',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'inline-flex size-11 shrink-0 items-center justify-center rounded-full text-sm font-bold',
          roleTint[acc.role],
        )}
      >
        {initials(acc.name)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[15px] font-semibold">{acc.name}</span>
          <span className="rounded-full bg-surface-2 px-2 text-[11px] font-semibold text-muted">
            {demoShortLabel(acc)}
          </span>
          {verb &&
            (start ? (
              <span className="rounded-full bg-brand px-2 text-[11px] font-semibold text-brand-fg">{verb}</span>
            ) : (
              <span className="rounded-full border border-brand/40 px-2 text-[11px] font-semibold text-brand-ink">
                {verb}
              </span>
            ))}
        </span>
        <span className="mt-0.5 block text-xs text-muted">
          {acc.title}
          {acc.facility_name ? ` · ${acc.facility_name}` : ''}
        </span>
        <span className="mt-1.5 block text-[13px] leading-5 text-muted">
          {busy ? t('login.signingIn', { name: acc.name }) : acc.description}
        </span>
      </span>
      {busy ? (
        <Spinner size={16} className="mt-1 shrink-0" />
      ) : (
        <LogIn className="mt-1 size-4 shrink-0 text-subtle transition-colors group-hover:text-brand" aria-hidden />
      )}
    </button>
  )
}

/** Public GET /health: online, simulated date, explanation mode, version. Nothing while loading or on error. */
function LiveStrip() {
  const { t, i18n } = useTranslation()
  const health = useHealth()
  if (!health.data) return null
  const h = health.data
  return (
    <ul aria-label={t('login.live.label')} className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-white/85">
      <li className="inline-flex items-center gap-1.5">
        <span aria-hidden className="size-2 rounded-full bg-white" />
        {t('login.live.online')}
      </li>
      <li className="tabular-nums">{t('login.live.simDate', { date: formatDate(h.sim_date, i18n.language) })}</li>
      <li>{t(h.llm_enabled ? 'login.live.llm' : 'login.live.template')}</li>
      {h.version && <li className="font-mono opacity-70">v{h.version}</li>}
    </ul>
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

  const adminAcc = demo.data?.find((a) => a.role === 'ADMIN' && a.available)
  const startTour = async () => {
    if (!adminAcc) return
    setError(null)
    setPending('judge')
    try {
      await switchDemo(adminAcc.email)
      useTour.getState().start()
      navigate('/', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPending(null)
    }
  }
  const ordered = demo.data ? [...demo.data].sort((a, b) => storyRank(a) - storyRank(b)) : undefined

  const demoOff = demo.isError && isApiError(demo.error) && (demo.error.status === 404 || demo.error.status === 403)
  const bullets = [
    { icon: LineChart, text: t('login.bullets.predict') },
    { icon: ArrowLeftRight, text: t('login.bullets.act') },
    { icon: MessageSquareText, text: t('login.bullets.explain') },
  ]

  return (
    <div className="min-h-dvh bg-canvas pt-[var(--mr-ribbon-h)]">
      <SimulatedRibbon />
      <div className="grid min-h-[calc(100dvh-var(--mr-ribbon-h))] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        {/* Brand panel */}
        <section
          className="relative flex flex-col justify-between gap-8 overflow-hidden bg-brand-deep p-6 text-white sm:p-10 lg:sticky lg:top-[var(--mr-ribbon-h)] lg:h-[calc(100dvh-var(--mr-ribbon-h))]"
          style={{ backgroundImage: 'radial-gradient(120% 70% at 0% 0%, rgb(255 255 255 / .08), transparent 60%)' }}
        >
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-2">
              <span className="inline-flex size-9 items-center justify-center rounded-lg bg-white text-brand-deep">
                <BrandIcon className="size-5" aria-hidden />
              </span>
              <span className="text-lg font-bold tracking-tight">MedRelay</span>
            </span>
          </div>
          <RelayMotif className="hidden sm:block" />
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
          <div className="relative space-y-3">
            <LiveStrip />
            <p className="text-xs text-white/75">{t('app.simulatedLong')}</p>
          </div>
        </section>

        {/* Form + demo cards */}
        <section className="p-5 sm:p-10">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-8">
            <div className="flex items-center justify-end gap-2">
              <LanguageSwitch />
              <ThemeToggle />
            </div>

            {adminAcc && (
              <div className="flex animate-slide-up gap-4 rounded-xl border border-brand/30 bg-brand-soft p-4 sm:p-5">
                <span
                  aria-hidden
                  className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-brand text-brand-fg"
                >
                  <PlayCircle className="size-5" />
                </span>
                <div className="min-w-0">
                  <h2 className="text-base font-semibold">{t('login.judge.title')}</h2>
                  <p className="mt-1 text-sm text-muted">{t('login.judge.body')}</p>
                  <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
                    <Button
                      onClick={() => void startTour()}
                      loading={pending === 'judge'}
                      disabled={pending !== null}
                      aria-busy={pending === 'judge' || undefined}
                      // The Tamil label is wider than a phone: let it wrap instead of widening the page.
                      className="min-h-11 max-w-full whitespace-normal"
                    >
                      {t('login.judge.start')}
                      <ArrowRight className="size-4" aria-hidden />
                    </Button>
                    <span className="text-sm text-muted">{t('login.judge.or')}</span>
                  </div>
                </div>
              </div>
            )}

            <div>
              <h2 className="text-xl font-semibold">{t('login.demoTitle')}</h2>
              <p className="mt-1 text-sm text-muted">{t('login.hintPeople')}</p>
              <div className="mt-4 grid gap-3 md:grid-cols-2">
                {demo.isLoading &&
                  Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
                {ordered?.map((acc) => (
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
                  <button
                    type="button"
                    className="font-semibold text-brand-ink underline"
                    onClick={() => demo.refetch()}
                  >
                    {t('common.retry')}
                  </button>
                </p>
              )}
            </div>

            <div className="flex items-center gap-3 text-xs font-medium text-muted" aria-hidden>
              <span className="h-px flex-1 bg-line" />
              {t('login.orEmail')}
              <span className="h-px flex-1 bg-line" />
            </div>

            <form onSubmit={submit} className="max-w-md space-y-4" noValidate aria-labelledby="login-form-title">
              <h2 id="login-form-title" className="sr-only">
                {t('login.title')}
              </h2>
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
              <Button
                type="submit"
                loading={pending === 'form'}
                disabled={!email || !password || pending !== null}
                className="w-full sm:w-auto"
              >
                {t('login.submit')}
              </Button>
            </form>
          </div>
        </section>
      </div>
    </div>
  )
}
