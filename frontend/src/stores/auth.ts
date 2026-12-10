// Auth store (zustand, persisted to localStorage): token, user, login, logout, switchDemoAccount.
// useCan(permission) checks the permission strings returned by /auth/me.
// demoShortLabel(acc): 'Admin', 'Pharmacist B'...; demoRoleVerb(acc): what that person does in the story, translated.
import { create } from 'zustand'
import i18n from '@/i18n'
import { createJSONStorage, persist } from 'zustand/middleware'
import { api, setAuthBridge } from '@/api/client'
import type { DemoAccount, LoginOut, Permission, User } from '@/api/types'

export type AuthState = {
  token: string | null
  user: User | null
  login: (email: string, password: string) => Promise<User>
  logout: () => void
  /** One-click demo quick-switch using the shared demo password from /auth/demo-accounts. */
  switchDemoAccount: (email: string) => Promise<User>
  setUser: (user: User) => void
}

/** Listeners notified when the signed-in identity changes (the query cache is cleared on change). */
type IdentityListener = () => void
const identityListeners = new Set<IdentityListener>()
export function onIdentityChange(fn: IdentityListener): () => void {
  identityListeners.add(fn)
  return () => identityListeners.delete(fn)
}
function emitIdentityChange() {
  identityListeners.forEach((fn) => fn())
}

export const useAuth = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      user: null,
      login: async (email, password) => {
        const out = await api.post<LoginOut>('/auth/login', { email: email.trim(), password })
        set({ token: out.access_token, user: out.user })
        emitIdentityChange()
        return out.user
      },
      logout: () => {
        set({ token: null, user: null })
        emitIdentityChange()
      },
      switchDemoAccount: async (email) => {
        const accounts = await api.get<DemoAccount[]>('/auth/demo-accounts')
        const acc = accounts.find((a) => a.email.toLowerCase() === email.toLowerCase())
        const password = acc?.password ?? accounts[0]?.password
        if (!password) throw new Error('Demo accounts are not available')
        const out = await api.post<LoginOut>('/auth/login', { email, password })
        set({ token: out.access_token, user: out.user })
        emitIdentityChange()
        return out.user
      },
      setUser: (user) => set({ user }),
    }),
    {
      name: 'medrelay-auth',
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ token: s.token, user: s.user }),
    },
  ),
)

setAuthBridge({
  getToken: () => useAuth.getState().token,
  onUnauthorized: () => {
    if (useAuth.getState().token) useAuth.getState().logout()
  },
})

export function hasPermission(user: User | null | undefined, permission: Permission): boolean {
  return !!user?.permissions?.includes(permission)
}

/** True when the signed-in user holds `permission` (e.g. "proposal:approve"). */
export function useCan(permission: Permission): boolean {
  return useAuth((s) => hasPermission(s.user, permission))
}

/** Short quick-switch label for a demo account: Admin, Officer, Pharmacist A, Pharmacist B, Warehouse, Auditor. */
export function demoShortLabel(acc: Pick<DemoAccount, 'email' | 'role' | 'name'>): string {
  switch (acc.role) {
    case 'ADMIN':
      return 'Admin'
    case 'OFFICER':
      return 'Officer'
    case 'WAREHOUSE':
      return 'Warehouse'
    case 'AUDITOR':
      return 'Auditor'
    case 'PHARMACIST': {
      const m = /pharmacist[._-]?([a-z0-9])/i.exec(acc.email)
      return m ? `Pharmacist ${m[1].toUpperCase()}` : 'Pharmacist'
    }
    default:
      return acc.name
  }
}

/**
 * What a demo person does in the story, in the UI language: ADMIN 'Start here', OFFICER 'Approves transfers',
 * Pharmacist B 'Dispatches' (donor), Pharmacist A 'Receives' (receiver), WAREHOUSE 'Purchase orders',
 * AUDITOR 'Read-only · audit log'. Returns '' for anything else.
 */
export function demoRoleVerb(acc: Pick<DemoAccount, 'email' | 'role'>): string {
  let key: string | null = null
  switch (acc.role) {
    case 'ADMIN':
      key = 'admin'
      break
    case 'OFFICER':
      key = 'officer'
      break
    case 'WAREHOUSE':
      key = 'warehouse'
      break
    case 'AUDITOR':
      key = 'auditor'
      break
    case 'PHARMACIST':
      if (/pharmacist[._-]?b/i.test(acc.email)) key = 'donor'
      else if (/pharmacist[._-]?a/i.test(acc.email)) key = 'receiver'
      break
  }
  return key ? i18n.t(`demo.verb.${key}`) : ''
}

export function initials(name: string): string {
  const parts = name
    .replace(/^(dr|mr|mrs|ms)\.?\s+/i, '')
    .split(/[\s.]+/)
    .filter(Boolean)
  const a = parts[0]?.[0] ?? '?'
  const b = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (a + b).toUpperCase()
}
