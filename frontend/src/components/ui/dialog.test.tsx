import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Dialog } from './dialog'

function Harness({ onClose }: { onClose: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <Dialog
        open={open}
        onClose={() => {
          onClose()
          setOpen(false)
        }}
        title="Edit quantity"
        footer={<button type="button">Save</button>}
      >
        <input aria-label="Quantity" />
      </Dialog>
    </>
  )
}

describe('Dialog focus management', () => {
  it('moves focus inside, traps Tab both ways, closes on Escape and returns focus to the trigger', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<Harness onClose={onClose} />)
    const trigger = screen.getByRole('button', { name: 'Open' })
    await user.click(trigger)

    const dialog = screen.getByRole('dialog', { name: 'Edit quantity' })
    const items = Array.from(dialog.querySelectorAll<HTMLElement>('button, input'))
    expect(items.length).toBeGreaterThanOrEqual(3)
    const first = items[0]
    const last = items[items.length - 1]
    expect(first).toHaveFocus()

    last.focus()
    await user.tab()
    expect(first).toHaveFocus()
    await user.tab({ shift: true })
    expect(last).toHaveFocus()

    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })
})
