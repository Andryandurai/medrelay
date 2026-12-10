// Sidebar: logo + role-aware nav grouped See / Predict / Act / Learn. Props: collapsed? (icon rail), showLogo?,
// onNavigate? (closes the mobile drawer), onToggleCollapse? (desktop collapse button).
import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { BrandIcon, canSeeNavItem, NAV } from '@/app/nav'
import { useAuth } from '@/stores/auth'
import { cn } from '@/lib/utils'

export function Logo({ collapsed }: { collapsed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="inline-flex size-8 items-center justify-center rounded-lg bg-brand text-brand-fg">
        <BrandIcon className="size-5" aria-hidden />
      </span>
      {!collapsed && <span className="text-base font-bold tracking-tight">MedRelay</span>}
    </span>
  )
}

export function Sidebar({
  collapsed,
  onNavigate,
  onToggleCollapse,
  showLogo = true,
}: {
  showLogo?: boolean
  collapsed?: boolean
  onNavigate?: () => void
  onToggleCollapse?: () => void
}) {
  const { t } = useTranslation()
  const user = useAuth((s) => s.user)
  return (
    <div className="flex h-full flex-col">
      {showLogo && (
        <div className={cn('flex h-16 items-center border-b border-line', collapsed ? 'justify-center px-2' : 'px-4')}>
          <NavLink to="/" onClick={onNavigate} aria-label={t('nav.home')} className="rounded-lg">
            <Logo collapsed={collapsed} />
          </NavLink>
        </div>
      )}
      <nav aria-label={t('nav.main')} className="flex-1 overflow-y-auto px-2 py-3">
        {NAV.map((g) => {
          const items = g.items.filter((i) => canSeeNavItem(user, i))
          if (!items.length) return null
          return (
            <div key={g.key} className="mb-4">
              {collapsed ? (
                <div className="mx-3 mb-1 border-t border-line" aria-hidden />
              ) : (
                <p className="px-3 pb-1.5 text-[11px] font-semibold tracking-wider text-subtle uppercase">
                  {t(`nav.groups.${g.key}`)}
                </p>
              )}
              <ul className="space-y-0.5">
                {items.map((i) => (
                  <li key={i.to}>
                    <NavLink
                      to={i.to}
                      end={i.end}
                      onClick={onNavigate}
                      title={collapsed ? t(i.labelKey) : undefined}
                      className={({ isActive }) =>
                        cn(
                          'group relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium transition-colors duration-150',
                          collapsed && 'justify-center px-0',
                          isActive
                            ? 'bg-brand-soft text-brand-ink before:absolute before:inset-y-2 before:-left-2 before:w-[3px] before:rounded-r-full before:bg-brand'
                            : 'text-muted hover:bg-surface-2 hover:text-ink',
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <i.icon
                            className={cn(
                              'size-5 shrink-0 transition-colors duration-150',
                              isActive ? 'text-brand' : 'text-subtle group-hover:text-ink',
                            )}
                            aria-hidden
                          />
                          <span className={cn(collapsed && 'sr-only')}>{t(i.labelKey)}</span>
                        </>
                      )}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          )
        })}
      </nav>
      {onToggleCollapse && (
        <div className="border-t border-line p-2">
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={collapsed ? t('nav.expand') : t('nav.collapse')}
            className={cn(
              'flex min-h-11 w-full items-center gap-3 rounded-lg px-3 text-sm text-muted hover:bg-surface-2 hover:text-ink',
              collapsed && 'justify-center px-0',
            )}
          >
            {collapsed ? (
              <PanelLeftOpen className="size-5" aria-hidden />
            ) : (
              <PanelLeftClose className="size-5" aria-hidden />
            )}
            {!collapsed && <span>{t('nav.collapse')}</span>}
          </button>
        </div>
      )}
    </div>
  )
}
