// Copilot entry points: the top-bar launcher, Ctrl+/ and a bare "/" (not while typing), and the command palette's
// 'Ask MedRelay: "<query>"' action, which opens the drawer with that question (the panel asks it: POST /copilot/ask).
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { User } from '@/api/types'
import { AppShell } from '@/components/layout/AppShell'
import { useAuth } from '@/stores/auth'
import { useCopilot } from '@/stores/copilot'
import { useCopilotHistory } from './history'

const admin: User = {
  id: 1,
  email: 'admin@medrelay.demo',
  name: 'Demo Admin',
  title: 'District admin',
  role: 'ADMIN',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['audit:read', 'upload:manage', 'settings:manage'],
}

function renderShell() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<input aria-label="page field" />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </Providers>,
  )
}

describe('copilot entry points', () => {
  beforeEach(() => {
    useAuth.setState({ token: 't', user: admin })
    useCopilot.setState({ open: false, initialQuestion: undefined, nonce: 0 })
    useCopilotHistory.setState({ owner: null, items: [], langChoice: null, lastNonce: null })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      if (String(input).includes('/sim/state'))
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
      return new Response('[]', { status: 200 })
    })
  })
  afterEach(() => vi.restoreAllMocks())

  it('opens from the top-bar launcher and closes with Escape', async () => {
    renderShell()
    const launcher = screen.getByRole('button', { name: 'Ask MedRelay' })
    expect(launcher).toHaveAttribute('data-tour', 'tour-copilot-launcher')
    fireEvent.click(launcher)
    expect(await screen.findByRole('dialog', { name: 'Ask MedRelay' })).toBeInTheDocument()
    // The lazy panel is in: its question box takes the focus (the first lazy import can be slow under load).
    const box = await screen.findByRole('textbox', { name: 'Your question' }, { timeout: 8000 })
    await waitFor(() => expect(box).toHaveFocus())
    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Ask MedRelay' })).toBeNull())
  })

  it('Ctrl+/ toggles; a bare "/" opens only when not typing', async () => {
    renderShell()
    fireEvent.keyDown(document, { key: '/', ctrlKey: true })
    expect(await screen.findByRole('dialog', { name: 'Ask MedRelay' })).toBeInTheDocument()
    fireEvent.keyDown(document, { key: '/', ctrlKey: true })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Ask MedRelay' })).toBeNull())
    const field = screen.getByLabelText('page field')
    field.focus()
    fireEvent.keyDown(field, { key: '/' })
    expect(useCopilot.getState().open).toBe(false)
    field.blur()
    fireEvent.keyDown(document.body, { key: '/' })
    expect(await screen.findByRole('dialog', { name: 'Ask MedRelay' })).toBeInTheDocument()
  })

  it('the palette offers "Ask MedRelay" for the typed text, after the best match', async () => {
    renderShell()
    fireEvent.keyDown(document, { key: 'k', ctrlKey: true })
    const box = await screen.findByRole('combobox')
    fireEvent.change(box, { target: { value: 'impact' } })
    expect(screen.getByRole('option', { name: /Impact/ })).toHaveAttribute('aria-selected', 'true')
    const options = screen.getAllByRole('option')
    const ask = options[options.length - 1]
    expect(ask).toHaveTextContent('Ask MedRelay: “impact”')
    fireEvent.click(ask)
    const dialog = await screen.findByRole('dialog', { name: 'Ask MedRelay' })
    // The panel shows the question in the conversation and asks it once.
    expect(await within(dialog).findByText('impact', { selector: 'span[lang]' }, { timeout: 8000 })).toBeInTheDocument()
    expect(useCopilot.getState().initialQuestion).toBe('impact')
    const asks = vi.mocked(globalThis.fetch).mock.calls.filter(([u]) => String(u).includes('/copilot/ask'))
    expect(asks).toHaveLength(1)
    expect(JSON.parse(String(asks[0][1]?.body))).toEqual({ question: 'impact', lang: 'en' })
  })

  it('shows "How it works" for everyone and "Data & trust" with upload:manage or audit:read', () => {
    renderShell()
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(nav).toHaveTextContent('How it works')
    expect(nav).toHaveTextContent('Data & trust')
    act(() => useAuth.setState({ user: { ...admin, role: 'OFFICER', permissions: ['proposal:approve'] } }))
    expect(screen.getByRole('navigation', { name: 'Main navigation' })).not.toHaveTextContent('Data & trust')
    expect(screen.getByRole('navigation', { name: 'Main navigation' })).toHaveTextContent('How it works')
  })
})
