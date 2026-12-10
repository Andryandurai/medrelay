// Auth: the signed-in user and the demo accounts.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { DemoAccount, User } from '../types'
import { queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

export const useMe = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.me(), queryFn: () => api.get<User>('/auth/me'), ...queryDefaults(opts) })

export const useDemoAccounts = (opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.demoAccounts(),
    queryFn: () => api.get<DemoAccount[]>('/auth/demo-accounts', undefined),
    staleTime: 5 * 60_000,
    retry: false,
    ...queryDefaults(opts),
  })
