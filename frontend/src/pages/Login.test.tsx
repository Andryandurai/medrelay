import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import Login from './Login'

const roles = [
  ['admin@medrelay.demo', 'ADMIN'],
  ['officer@medrelay.demo', 'OFFICER'],
  ['pharmacist.a@medrelay.demo', 'PHARMACIST'],
  ['pharmacist.b@medrelay.demo', 'PHARMACIST'],
  ['warehouse@medrelay.demo', 'WAREHOUSE'],
  ['auditor@medrelay.demo', 'AUDITOR'],
] as const
const accounts = roles.map(([email, role], i) => ({
  email,
  role,
  name: `Demo Person ${i + 1}`,
  title: `${role} title`,
  description: `Can do ${role} things`,
  facility_name: null,
  password: 'shared-demo',
  available: true,
}))

describe('Login page', () => {
  beforeEach(() => useAuth.setState({ token: null, user: null }))
  afterEach(() => vi.restoreAllMocks())

  it('shows the ribbon and six demo cards; one click signs in', async () => {
    const posted: unknown[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.endsWith('/auth/demo-accounts')) return new Response(JSON.stringify(accounts), { status: 200 })
      if (url.endsWith('/auth/login')) {
        posted.push(JSON.parse(String(init?.body)))
        return new Response(
          JSON.stringify({
            access_token: 'tok',
            token_type: 'bearer',
            user: { id: 1, email: 'officer@medrelay.demo', name: 'Demo Person 2', title: '', role: 'OFFICER', facility_id: null, facility_name: null, facility_label: null, scope: 'NETWORK', permissions: [] },
          }),
          { status: 200 },
        )
      }
      return new Response('{}', { status: 404 })
    })
    render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter initialEntries={['/login']}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/" element={<p>home</p>} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
    expect(screen.getAllByText('SIMULATED DATA').length).toBeGreaterThan(0)
    expect(screen.getByText('Medicines where they are needed, before they run out.')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Demo Person 6')).toBeInTheDocument())
    expect(screen.getByText('Pharmacist A')).toBeInTheDocument()
    expect(screen.getByText('Pharmacist B')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Demo Person 2'))
    await waitFor(() => expect(screen.getByText('home')).toBeInTheDocument())
    expect(posted[0]).toEqual({ email: 'officer@medrelay.demo', password: 'shared-demo' })
    expect(useAuth.getState().token).toBe('tok')
  })
})
