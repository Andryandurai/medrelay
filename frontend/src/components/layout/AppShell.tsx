// AppShell: SIMULATED DATA ribbon + collapsible left sidebar (drawer under 1024 px) + top bar + page outlet.
// Pages render inside <main id="main">; they should start with <PageHeader/>. Each page fades in (animate-page-in,
// keyed on the pathname only, so ?query changes do not re-animate) while the shell stays still. Also mounts the
// guided demo panel (GuidedDemo), the Ctrl K command palette and the copilot host (Ctrl / drawer) once.
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Outlet, useLocation } from 'react-router-dom'
import { useUi } from '@/stores/ui'
import { cn } from '@/lib/utils'
import { SimulatedRibbon } from '../SimulatedRibbon'
import { Drawer } from '../ui/dialog'
import { GuidedDemo } from '../tour/GuidedDemo'
import { CopilotHost, CopilotLauncher } from '../copilot/CopilotLauncher'
import { CommandPalette } from './CommandPalette'
import { Sidebar } from './Sidebar'
import { LanguageSwitch, ThemeToggle, TopBar } from './TopBar'

export function AppShell() {
  const { t } = useTranslation()
  const collapsed = useUi((s) => s.sidebarCollapsed)
  const toggleSidebar = useUi((s) => s.toggleSidebar)
  const mobileOpen = useUi((s) => s.mobileNavOpen)
  const setMobileOpen = useUi((s) => s.setMobileNavOpen)
  const loc = useLocation()
  useEffect(() => setMobileOpen(false), [loc.pathname, setMobileOpen])
  useEffect(() => {
    window.scrollTo?.(0, 0)
  }, [loc.pathname])

  return (
    <div className="min-h-dvh bg-canvas pt-[var(--mr-ribbon-h)]">
      <a href="#main" className="mr-skip-link">
        {t('app.skip')}
      </a>
      <SimulatedRibbon />
      <aside
        className={cn(
          'fixed top-[var(--mr-ribbon-h)] bottom-0 left-0 z-40 hidden border-r border-line bg-surface transition-[width] duration-200 ease-out lg:block',
          collapsed ? 'w-[4.5rem]' : 'w-60',
        )}
      >
        <Sidebar collapsed={collapsed} onToggleCollapse={toggleSidebar} />
      </aside>
      <Drawer open={mobileOpen} onClose={() => setMobileOpen(false)} side="left" width="17rem" title="MedRelay">
        <Sidebar showLogo={false} onNavigate={() => setMobileOpen(false)} />
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- closes the drawer after the copilot button inside is activated (Enter and Space fire this click too) */}
        <div className="border-t border-line p-2" onClick={() => setMobileOpen(false)}>
          <CopilotLauncher variant="menu" />
        </div>
        <div className="flex items-center gap-2 border-t border-line p-4 sm:hidden">
          <LanguageSwitch />
          <ThemeToggle />
        </div>
      </Drawer>
      <div className={cn('transition-[padding] duration-200 ease-out', collapsed ? 'lg:pl-[4.5rem]' : 'lg:pl-60')}>
        <TopBar onOpenMenu={() => setMobileOpen(true)} />
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1600px] p-3 outline-none sm:p-5 lg:p-6">
          <div key={loc.pathname} className="animate-page-in">
            <Outlet />
          </div>
        </main>
      </div>
      <GuidedDemo />
      <CommandPalette />
      <CopilotHost />
    </div>
  )
}
