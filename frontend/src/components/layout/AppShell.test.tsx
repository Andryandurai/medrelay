import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { User } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { AppShell } from './AppShell'

const pharmacist: User = {
  id: 3,
  email: 'pharmacist.a@medrelay.demo',
  name: 'Demo Pharmacist',
  title: 'Pharmacist',
  role: 'PHARMACIST',
  facility_id: 1,
  facility_name: 'Facility A',
  facility_label: 'A',
  scope: 'FACILITY',
  permissions: ['transfer:dispatch', 'transfer:receive'],
}

function mockApi() {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = String(input)
    if (url.includes('/sim/state'))
      return new Response(
        JSON.stringify({
          current_sim_date: '2026-12-09',
          seed: 1,
          scenario0_loaded: true,
          active_scenarios: [],
          latest_run_id: null,
          demo_mode: true,
          llm_enabled: false,
          scenarios: [],
        }),
        { status: 200 },
      )
    if (url.includes('/alerts'))
      return new Response(
        JSON.stringify([
          {
            id: 1,
            type: 'RISK',
            severity: 'CRITICAL',
            facility: null,
            medicine: null,
            message: 'm',
            subject_type: null,
            subject_id: null,
            created_sim_date: '2026-12-09',
            read: false,
          },
        ]),
        { status: 200 },
      )
    return new Response('[]', { status: 200 })
  })
}

function renderShell() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<p>page body</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

describe('AppShell', () => {
  afterEach(() => vi.restoreAllMocks())

  it('renders ribbon, role-aware nav, sim date and unread alerts', async () => {
    useAuth.setState({ token: 't', user: pharmacist })
    mockApi()
    renderShell()
    expect(screen.getByText('page body')).toBeInTheDocument()
    expect(screen.getAllByText('SIMULATED DATA').length).toBeGreaterThan(0)
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByText('Command Centre')).toBeInTheDocument()
    expect(within(nav).queryByText('Audit log')).toBeNull()
    expect(within(nav).queryByText('Settings')).toBeNull()
    await waitFor(() => expect(screen.getAllByText('9 Dec 2026').length).toBeGreaterThan(0))
    expect(screen.queryByText('+1 day')).toBeNull()
    await waitFor(() => expect(screen.getByLabelText('1 unread alert')).toBeInTheDocument())
  })

  it('shows Audit/Settings and +1 day for an admin', async () => {
    useAuth.setState({
      token: 't',
      user: {
        ...pharmacist,
        role: 'ADMIN',
        scope: 'NETWORK',
        permissions: ['audit:read', 'settings:manage', 'sim:control'],
      },
    })
    mockApi()
    renderShell()
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByText('Audit log')).toBeInTheDocument()
    expect(within(nav).getByText('Settings')).toBeInTheDocument()
    expect(screen.getByText('+1 day')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Help' })).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).toBeNull()
    expect(screen.queryByRole('dialog', { name: 'Guided demo' })).toBeNull()
  })

  it('opens the command palette with Ctrl+K and closes it with Escape', async () => {
    useAuth.setState({
      token: 't',
      user: { ...pharmacist, role: 'ADMIN', scope: 'NETWORK', permissions: ['sim:control'] },
    })
    mockApi()
    renderShell()
    fireEvent.keyDown(document, { key: 'k', ctrlKey: true })
    const box = await screen.findByRole('combobox')
    expect(box).toHaveFocus()
    fireEvent.change(box, { target: { value: 'impact' } })
    expect(screen.getByRole('option', { name: /Impact/ })).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('combobox')).toBeNull())
  })
})
