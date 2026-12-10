// Route guards. RequireAuth: redirects to /login?next=<path> without a token and refreshes the user from
// /auth/me (permissions may change). RequirePermission: renders a "no access" state without the permission.
import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useMe } from '@/api/hooks'
import type { Permission } from '@/api/types'
import { useAuth, useCan } from '@/stores/auth'
import { EmptyState } from '@/components/ui/states'
import { Lock } from 'lucide-react'

export function RequireAuth() {
  const token = useAuth((s) => s.token)
  const setUser = useAuth((s) => s.setUser)
  const loc = useLocation()
  const me = useMe({ enabled: !!token, staleTime: 5 * 60_000 })
  useEffect(() => {
    if (me.data) setUser(me.data)
  }, [me.data, setUser])
  if (!token) {
    const next = loc.pathname + loc.search
    return <Navigate to={next && next !== '/' ? `/login?next=${encodeURIComponent(next)}` : '/login'} replace />
  }
  return <Outlet />
}

export function RequirePermission({ perm, children }: { perm: Permission; children: ReactNode }) {
  const can = useCan(perm)
  const { t } = useTranslation()
  if (!can)
    return (
      <>
        <h1 className="sr-only">{t('common.noAccess')}</h1>
        <EmptyState icon={Lock} title={t('common.noAccess')} description={perm} />
      </>
    )
  return <>{children}</>
}
