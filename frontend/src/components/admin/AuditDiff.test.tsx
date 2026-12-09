import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import './i18n'
import { AuditDiff, diffFields } from './AuditDiff'

describe('AuditDiff', () => {
  it('lists changed fields first', () => {
    const d = diffFields({ status: 'PROPOSED', qty: 100, note: 'x' }, { status: 'APPROVED', qty: 100, approved_by: 2 })
    expect(d.map((f) => [f.key, f.changed])).toEqual([
      ['approved_by', true],
      ['note', true],
      ['status', true],
      ['qty', false],
    ])
  })

  it('renders before -> after with a changed count, or a no-data message', () => {
    const { rerender } = render(<AuditDiff before={{ status: 'PROPOSED' }} after={{ status: 'APPROVED' }} />)
    expect(screen.getByText('1 field changed')).toBeInTheDocument()
    expect(screen.getByText('PROPOSED')).toBeInTheDocument()
    expect(screen.getByText('APPROVED')).toBeInTheDocument()
    rerender(<AuditDiff before={null} after={null} />)
    expect(screen.getByText('No before/after data recorded for this entry.')).toBeInTheDocument()
  })
})
