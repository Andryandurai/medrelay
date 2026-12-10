// UserMenu: avatar + name/role; dropdown with one-click demo quick-switch (Admin, Officer, Pharmacist A,
// Pharmacist B, Warehouse, Auditor) from GET /auth/demo-accounts, and Sign out. No props.
// The trigger reads "name / title · facility label" (never the raw role enum); each row's accessible name starts
// with the short label (E2E quickSwitch) and shows what that person does (demoRoleVerb). After a switch: a
// "Now viewing as" toast and a brief ring on the avatar.
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Check, ChevronDown, LogOut } from 'lucide-react'
import { useDemoAccounts } from '@/api/hooks'
import { demoRoleVerb, demoShortLabel, initials, useAuth } from '@/stores/auth'
import { cn } from '@/lib/utils'
import { Popover } from '../ui/popover'
import { Spinner } from '../ui/spinner'
import { toast } from '../ui/toast'

export function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-xs font-bold text-brand-ink',
        className,
      )}
    >
      {initials(name)}
    </span>
  )
}

export function UserMenu() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const user = useAuth((s) => s.user)
  const logout = useAuth((s) => s.logout)
  const switchDemo = useAuth((s) => s.switchDemoAccount)
  const demo = useDemoAccounts()
  const [switching, setSwitching] = useState<string | null>(null)
  const [justSwitched, setJustSwitched] = useState(false)
  useEffect(() => {
    if (!justSwitched) return
    const timer = setTimeout(() => setJustSwitched(false), 1200)
    return () => clearTimeout(timer)
  }, [justSwitched])
  if (!user) return null
  const accounts = (demo.data ?? []).filter((a) => a.available !== false)

  return (
    <Popover
      label={t('topbar.userMenu')}
      className="w-72"
      trigger={(p) => (
        <button
          type="button"
          {...p}
          className="inline-flex min-h-11 items-center gap-2 rounded-lg px-1.5 hover:bg-surface-2 sm:pr-3"
        >
          <span className="sr-only">{t('topbar.userMenu')}: </span>
          <Avatar name={user.name} className={cn(justSwitched && 'animate-pop ring-2 ring-brand')} />
          <span className="sr-only min-w-0 text-left leading-tight md:not-sr-only md:block">
            <span className="block max-w-40 truncate text-sm font-semibold">{user.name}</span>
            <span className="block max-w-40 truncate text-xs text-muted">
              {user.title}
              {user.facility_label ? ` · ${user.facility_label}` : ''}
            </span>
          </span>
          <ChevronDown className="hidden size-4 shrink-0 text-subtle md:block" aria-hidden />
        </button>
      )}
    >
      {(close) => (
        <div className="py-2">
          <div className="border-b border-line px-4 pb-3">
            <p className="text-sm font-semibold">{user.name}</p>
            <p className="text-xs text-muted">{user.title}</p>
            {user.facility_name && <p className="text-xs text-subtle">{user.facility_name}</p>}
          </div>
          {accounts.length > 0 && (
            <div className="border-b border-line py-2">
              <p className="px-4 pb-1 text-[11px] font-semibold tracking-wider text-subtle uppercase">
                {t('topbar.switchHeading')}
              </p>
              <ul>
                {accounts.map((a) => {
                  const current = a.email.toLowerCase() === user.email.toLowerCase()
                  return (
                    <li key={a.email}>
                      <button
                        type="button"
                        disabled={current || switching !== null}
                        aria-current={current || undefined}
                        className="flex min-h-11 w-full items-center gap-3 px-4 text-left text-sm hover:bg-surface-2 disabled:cursor-default"
                        onClick={async () => {
                          setSwitching(a.email)
                          try {
                            const u = await switchDemo(a.email)
                            toast.success(t('topbar.nowViewing', { name: u.name }), a.description)
                            setJustSwitched(true)
                            close()
                            navigate('/')
                          } catch (e) {
                            toast.error(e)
                          } finally {
                            setSwitching(null)
                          }
                        }}
                      >
                        <Avatar name={a.name} className="size-7 text-[10px]" />
                        <span className="min-w-0 flex-1">
                          <span className="block font-medium">{demoShortLabel(a)}</span>
                          <span className="block truncate text-xs text-muted">
                            {a.name}
                            {demoRoleVerb(a) ? ` · ${demoRoleVerb(a)}` : ''}
                          </span>
                        </span>
                        {switching === a.email ? (
                          <Spinner size={16} />
                        ) : current ? (
                          <Check className="size-4 text-brand" aria-hidden />
                        ) : null}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
          <button
            type="button"
            className="flex min-h-11 w-full items-center gap-3 px-4 text-left text-sm hover:bg-surface-2"
            onClick={() => {
              close()
              logout()
              navigate('/login')
            }}
          >
            <LogOut className="size-4 text-muted" aria-hidden />
            {t('topbar.signOut')}
          </button>
        </div>
      )}
    </Popover>
  )
}
