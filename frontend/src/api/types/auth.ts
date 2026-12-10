// Auth: the signed-in user, login, and the demo accounts.
import type { Role } from './common'

export type User = {
  id: number
  email: string
  name: string
  title: string
  role: Role
  facility_id: number | null
  facility_name: string | null
  facility_label: string | null
  scope: 'NETWORK' | 'FACILITY'
  permissions: string[]
}

export type LoginIn = { email: string; password: string }
export type LoginOut = { access_token: string; token_type: 'bearer'; user: User }

export type DemoAccount = {
  email: string
  name: string
  role: Role
  title: string
  description: string
  facility_name: string | null
  password: string
  available: boolean
}
