import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Tabs } from './tabs'

const TABS = [
  { value: 'a', label: 'Alpha' },
  { value: 'b', label: 'Beta' },
  { value: 'c', label: 'Gamma' },
]

function Harness() {
  const [value, setValue] = useState('a')
  return <Tabs tabs={TABS} value={value} onValueChange={setValue} ariaLabel="Views" />
}

describe('Tabs keyboard navigation', () => {
  it('moves the selection and focus with ArrowRight, ArrowLeft, Home and End (roving tabindex)', async () => {
    const user = userEvent.setup()
    render(<Harness />)
    const [alpha, beta, gamma] = screen.getAllByRole('tab')
    expect(alpha).toHaveAttribute('aria-selected', 'true')
    expect(alpha).toHaveAttribute('tabindex', '0')
    expect(beta).toHaveAttribute('tabindex', '-1')

    await user.tab()
    expect(alpha).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(beta).toHaveAttribute('aria-selected', 'true')
    expect(beta).toHaveFocus()
    await user.keyboard('{End}')
    expect(gamma).toHaveAttribute('aria-selected', 'true')
    expect(gamma).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(alpha).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowLeft}')
    expect(gamma).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{Home}')
    expect(alpha).toHaveAttribute('aria-selected', 'true')
    expect(alpha).toHaveFocus()
    expect(screen.getByRole('tablist', { name: 'Views' })).toBeInTheDocument()
  })
})
