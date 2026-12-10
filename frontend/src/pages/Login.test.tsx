import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import { useAuth } from '@/stores/auth'
import { useTour } from '@/stores/tour'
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
            user: {
              id: 1,
              email: 'officer@medrelay.demo',
              name: 'Demo Person 2',
              title: '',
              role: 'OFFICER',
              facility_id: null,
              facility_name: null,
              facility_label: null,
              scope: 'NETWORK',
              permissions: [],
            },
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

  function mockApi(posted: unknown[] = []) {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.endsWith('/auth/demo-accounts')) return new Response(JSON.stringify(accounts), { status: 200 })
      if (url.endsWith('/health'))
        return new Response(
          JSON.stringify({
            status: 'ok',
            version: '0.9.1',
            sim_date: '2026-12-09',
            demo_mode: true,
            llm_enabled: false,
            routers: [],
            routers_failed: {},
          }),
          { status: 200 },
        )
      if (url.endsWith('/auth/login')) {
        posted.push(JSON.parse(String(init?.body)))
        return new Response(
          JSON.stringify({
            access_token: 'tok',
            token_type: 'bearer',
            user: {
              id: 1,
              email: 'admin@medrelay.demo',
              name: 'Demo Person 1',
              title: '',
              role: 'ADMIN',
              facility_id: null,
              facility_name: null,
              facility_label: null,
              scope: 'NETWORK',
              permissions: [],
            },
          }),
          { status: 200 },
        )
      }
      return new Response('{}', { status: 404 })
    })
  }

  function renderLogin() {
    return render(
      <Providers client={makeQueryClient()}>
        <MemoryRouter initialEntries={['/login']}>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/" element={<p>home</p>} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
  }

  it('orders the cards as the story (donor B before receiver A), with verb pills and the live strip', async () => {
    mockApi()
    renderLogin()
    await waitFor(() => expect(screen.getByText('Demo Person 6')).toBeInTheDocument())
    const names = screen
      .getAllByRole('button')
      .map((b) => b.textContent ?? '')
      .filter((n) => n.includes('Demo Person'))
      .map((n) => /Demo Person \d/.exec(n)?.[0])
    expect(names).toEqual([
      'Demo Person 1',
      'Demo Person 2',
      'Demo Person 4',
      'Demo Person 3',
      'Demo Person 5',
      'Demo Person 6',
    ])
    const admin = screen.getByRole('button', { name: /Demo Person 1/ })
    expect(admin).toHaveAccessibleName(expect.stringContaining('Admin'))
    expect(within(admin).getByText('Start here')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Demo Person 4/ })).toHaveTextContent('Dispatches')
    expect(screen.getByRole('button', { name: /Demo Person 3/ })).toHaveTextContent('Receives')
    const strip = await screen.findByRole('list', { name: 'System status' })
    expect(strip).toHaveTextContent('System online')
    expect(strip).toHaveTextContent('Simulated date 9 Dec 2026')
    expect(strip).toHaveTextContent('Explanations: template')
    expect(screen.getByText('Or sign in with email')).toBeInTheDocument()
  })

  it('Start guided demo signs in as the admin, starts the tour and lands on the Command Centre', async () => {
    useTour.getState().stop()
    const posted: unknown[] = []
    mockApi(posted)
    renderLogin()
    const start = await screen.findByRole('button', { name: 'Start guided demo' })
    expect(start).not.toHaveAccessibleName(expect.stringContaining('Demo Person'))
    await userEvent.click(start)
    await waitFor(() => expect(screen.getByText('home')).toBeInTheDocument())
    expect(posted[0]).toEqual({ email: 'admin@medrelay.demo', password: 'shared-demo' })
    expect(useTour.getState()).toMatchObject({ active: true, step: 0 })
    useTour.getState().stop()
  })
})
