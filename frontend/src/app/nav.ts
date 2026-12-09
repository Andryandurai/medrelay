// Navigation model: sidebar groups See / Predict / Act / Learn. `perm` hides an item without that permission.
// To add a page: add a route in routes.tsx and (if it belongs in the sidebar) an item here.
import {
  Activity,
  ArrowLeftRight,
  BarChart3,
  BrainCircuit,
  CalendarClock,
  FlaskConical,
  LayoutDashboard,
  MapPinned,
  ScrollText,
  Settings,
  ShoppingCart,
  Truck,
  type LucideIcon,
} from 'lucide-react'

export type NavItem = { to: string; labelKey: string; icon: LucideIcon; perm?: string; end?: boolean }
export type NavGroup = { key: 'see' | 'predict' | 'act' | 'learn'; items: NavItem[] }

export const NAV: NavGroup[] = [
  {
    key: 'see',
    items: [
      { to: '/', labelKey: 'nav.commandCentre', icon: LayoutDashboard, end: true },
      { to: '/availability', labelKey: 'nav.availability', icon: MapPinned },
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
      { to: '/audit', labelKey: 'nav.audit', icon: ScrollText, perm: 'audit:read' },
      { to: '/settings', labelKey: 'nav.settings', icon: Settings, perm: 'settings:manage' },
    ],
  },
]

export const BrandIcon = Activity
