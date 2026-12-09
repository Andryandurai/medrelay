import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { RiskChip, levelRank } from './RiskChip'
import { CoverRibbon } from './CoverRibbon'
import { ConstraintChecklist } from './ConstraintChecklist'

describe('RiskChip', () => {
  it('renders the text label for each level (never colour alone)', () => {
    for (const level of ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const) {
      const { unmount } = render(<RiskChip level={level} />)
      expect(screen.getByText(level)).toBeInTheDocument()
      unmount()
    }
  })
  it('renders an icon next to the label', () => {
    const { container } = render(<RiskChip level="CRITICAL" />)
    expect(container.querySelector('svg')).not.toBeNull()
  })
  it('shows a neutral label when there is no level', () => {
    render(<RiskChip level={null} />)
    expect(screen.getByText('NO DATA')).toBeInTheDocument()
  })
  it('ranks levels for sorting', () => {
    expect(levelRank('CRITICAL')).toBeLessThan(levelRank('LOW'))
    expect(levelRank(null)).toBe(4)
  })
})

describe('CoverRibbon', () => {
  it('labels days of cover and lead time for screen readers', () => {
    render(<CoverRibbon days_of_cover={4.24} lead_time_days={7} level="CRITICAL" />)
    expect(screen.getByRole('img')).toHaveAccessibleName('4.2 days of cover; lead time 7 days')
    expect(screen.getByText('4.2 days')).toBeInTheDocument()
  })
})

describe('ConstraintChecklist', () => {
  it('summarises failed checks', () => {
    render(
      <ConstraintChecklist
        checks={[
          { key: 'a', label: 'Donor keeps safety stock', passed: true, detail: '120 left' },
          { key: 'b', label: 'Arrives with enough shelf life', passed: false, detail: '12 days' },
        ]}
      />,
    )
    expect(screen.getByText('1 check failed')).toBeInTheDocument()
    expect(screen.getByText('Donor keeps safety stock')).toBeInTheDocument()
  })
})
