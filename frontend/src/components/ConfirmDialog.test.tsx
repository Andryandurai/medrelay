import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ConfirmDialog } from './ConfirmDialog'

describe('ConfirmDialog with a required reason', () => {
  it('refuses to confirm until a reason is typed, then passes the trimmed reason and closes', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    const onClose = vi.fn()
    render(
      <ConfirmDialog
        open
        onClose={onClose}
        onConfirm={onConfirm}
        title="Reject proposal"
        confirmLabel="Reject"
        reasonLabel="Reason"
        requireReason
        tone="danger"
      />,
    )
    const confirm = screen.getByRole('button', { name: 'Reject' })
    await user.click(confirm)
    expect(onConfirm).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(confirm).toBeDisabled()

    await user.type(screen.getByLabelText('Reason'), '  Donor needs it  ')
    expect(confirm).toBeEnabled()
    await user.click(confirm)
    expect(onConfirm).toHaveBeenCalledWith('Donor needs it')
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
