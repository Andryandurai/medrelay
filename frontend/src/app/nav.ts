// Navigation model: sidebar groups See / Predict / Act / Learn. `perm` hides an item without that permission;
// `anyPerm` hides it unless the user has at least one of them. Use canSeeNavItem() to filter (Sidebar, palette).
// To add a page: add a route in routes.tsx and (if it belongs in the sidebar) an item here.
import {
  Activity,
  ArrowLeftRight,
  BarChart3,
  BookOpenText,
  BrainCircuit,
  CalendarClock,
  DatabaseZap,
  FlaskConical,
  LayoutDashboard,
  MapPinned,
  ScrollText,
  Settings,
  ShoppingCart,
  Truck,
  type LucideIcon,
} from 'lucide-react'
import type { Permission, User } from '@/api/types'

export type NavItem = {
  to: string
  labelKey: string
  icon: LucideIcon
  perm?: Permission
  anyPerm?: Permission[]
  end?: boolean
}
export type NavGroup = { key: 'see' | 'predict' | 'act' | 'learn'; items: NavItem[] }

export const NAV: NavGroup[] = [
  {
    key: 'see',
    items: [
      { to: '/', labelKey: 'nav.commandCentre', icon: LayoutDashboard, end: true },
      { to: '/availability', labelKey: 'nav.availability', icon: MapPinned },
      { to: '/data', labelKey: 'nav.data', icon: DatabaseZap, anyPerm: ['upload:manage', 'audit:read'] },
    ],
  },
  {
    key: 'predict',
    items: [
      { to: '/expiry', labelKey: 'nav.expiry', icon: CalendarClock },
      { to: '/time-machine', labelKey: 'nav.timeMachine', icon: FlaskConical },
    ],
  },
  {
    key: 'act',
    items: [
      { to: '/redistribution', labelKey: 'nav.redistribution', icon: ArrowLeftRight },
      { to: '/transfers', labelKey: 'nav.transfers', icon: Truck },
      { to: '/procurement', labelKey: 'nav.procurement', icon: ShoppingCart },
    ],
  },
  {
    key: 'learn',
    items: [
      { to: '/impact', labelKey: 'nav.impact', icon: BarChart3 },
      { to: '/models', labelKey: 'nav.models', icon: BrainCircuit },
      { to: '/methodology', labelKey: 'nav.methodology', icon: BookOpenText },
      { to: '/audit', labelKey: 'nav.audit', icon: ScrollText, perm: 'audit:read' },
      { to: '/settings', labelKey: 'nav.settings', icon: Settings, perm: 'settings:manage' },
    ],
  },
]

export const BrandIcon = Activity

/** True when the user may see this nav item (perm and anyPerm both satisfied). */
export function canSeeNavItem(user: User | null | undefined, item: NavItem): boolean {
  const perms = user?.permissions ?? []
  if (item.perm && !perms.includes(item.perm)) return false
  if (item.anyPerm && !item.anyPerm.some((p) => perms.includes(p))) return false
  return true
}
