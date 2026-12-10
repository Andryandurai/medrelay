// Toast: two actions, 44 px dismiss, auto-dismiss pauses while hovered.
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { toast, Toaster, useToasts } from './toast'

describe('Toaster', () => {
  afterEach(() => {
    vi.useRealTimers()
    useToasts.setState({ toasts: [] })
  })

  it('shows up to two actions and pauses auto-dismiss on hover', () => {
    vi.useFakeTimers()
    const a = vi.fn()
    render(<Toaster />)
    act(() => {
      toast({
        title: 'Transfer approved',
        tone: 'success',
        durationMs: 1000,
        actions: [
          { label: 'Show on map', onClick: a },
          { label: 'Undo', onClick: () => {} },
        ],
      })
    })
    expect(screen.getByRole('button', { name: 'Show on map' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Dismiss' })).toBeInTheDocument()
    fireEvent.mouseEnter(screen.getByRole('status'))
    act(() => {
      vi.advanceTimersByTime(3000)
    })
    expect(screen.getByText('Transfer approved')).toBeInTheDocument()
    fireEvent.mouseLeave(screen.getByRole('status'))
    act(() => {
      vi.advanceTimersByTime(1100)
    })
    expect(screen.queryByText('Transfer approved')).toBeNull()
  })
})
