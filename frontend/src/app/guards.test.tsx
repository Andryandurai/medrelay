import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import type { User } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { RequireAuth, RequirePermission } from './guards'

function LoginProbe() {
  const loc = useLocation()
  return <p>login page {loc.search}</p>
}

const userWith = (permissions: string[]) =>
  ({ id: 1, name: 'Test Officer', role: 'OFFICER', permissions }) as unknown as User

afterEach(() => useAuth.setState({ token: null, user: null }))

describe('route guards', () => {
  it('sends a visitor without a token to /login with the page as ?next=', () => {
    useAuth.setState({ token: null, user: null })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={['/transfers']}>
          <Routes>
            <Route element={<RequireAuth />}>
              <Route path="/transfers" element={<p>transfers board</p>} />
            </Route>
            <Route path="/login" element={<LoginProbe />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByText('login page ?next=%2Ftransfers')).toBeInTheDocument()
    expect(screen.queryByText('transfers board')).not.toBeInTheDocument()
  })

  it('shows the no-access state without the permission and the page with it', () => {
    useAuth.setState({ token: 't', user: userWith(['briefing:read']) })
    const { rerender } = render(
      <RequirePermission perm="audit:read">
        <p>audit log</p>
      </RequirePermission>,
    )
    expect(screen.queryByText('audit log')).not.toBeInTheDocument()
    expect(screen.getByText('audit:read')).toBeInTheDocument()

    useAuth.setState({ user: userWith(['audit:read']) })
    rerender(
      <RequirePermission perm="audit:read">
        <p>audit log</p>
      </RequirePermission>,
    )
    expect(screen.getByText('audit log')).toBeInTheDocument()
  })
})
