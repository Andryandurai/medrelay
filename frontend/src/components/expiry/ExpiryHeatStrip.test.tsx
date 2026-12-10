import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ExpiryRow } from '@/api/types'
import './i18n'
import { bucketByWeek, ExpiryHeatStrip, intensityStep, mondayOf } from './ExpiryHeatStrip'

const fac = { id: 1, code: 'F1', name: 'Facility One', label: 'A' }
const med = {
  id: 7,
  code: 'M7',
  name: 'Amoxicillin',
  display_name: 'Medicine X · Amoxicillin 500 mg',
  label: 'X',
  ved_class: 'V' as const,
  cold_chain: false,
  unit: 'tablet',
}

function row(id: number, expiry_date: string, value: number, units = 10): ExpiryRow {
  return {
    id,
    batch_id: id,
    lot_no: `L${id}`,
    facility: fac,
    medicine: med,
    expiry_date,
    days_to_expiry: 0,
    qty_on_hand: units * 2,
    expected_consumed_before_expiry: units,
    units_at_risk: units,
    value_at_risk_inr: value,
    action: 'TRANSFER',
    expiry_week: mondayOf(expiry_date),
  }
}

describe('expiry week bucketing', () => {
  it('finds the ISO Monday of a date', () => {
    expect(mondayOf('2026-12-09')).toBe('2026-12-07') // Wednesday -> Monday
    expect(mondayOf('2026-12-07')).toBe('2026-12-07') // Monday stays
    expect(mondayOf('2026-12-13')).toBe('2026-12-07') // Sunday belongs to the same ISO week
  })

  it('buckets 13 weeks from the sim date and ignores rows outside', () => {
    const items = [
      row(1, '2026-12-10', 1000),
      row(2, '2026-12-12', 500),
      row(3, '2026-12-22', 200),
      row(4, '2027-06-01', 9999),
    ]
    const b = bucketByWeek(items, '2026-12-09')
    expect(b).toHaveLength(13)
    expect(b[0]).toEqual({ week: '2026-12-07', value: 1500, units: 20, count: 2 })
    expect(b[2]).toMatchObject({ week: '2026-12-21', value: 200, count: 1 })
    expect(b.reduce((s, x) => s + x.count, 0)).toBe(3)
  })

  it('maps value to an intensity step', () => {
    expect(intensityStep(0, 100)).toBe(0)
    expect(intensityStep(1, 100)).toBe(1)
    expect(intensityStep(100, 100)).toBe(5)
  })
})

describe('ExpiryHeatStrip', () => {
  it('renders 13 week buttons and selecting a week filters (click again clears)', async () => {
    const onSelect = vi.fn()
    const items = [row(1, '2026-12-10', 150000), row(2, '2026-12-23', 20000)]
    const { rerender } = render(
      <ExpiryHeatStrip items={items} startIso="2026-12-09" selected={null} onSelect={onSelect} />,
    )
    const weeks = screen.getAllByRole('button')
    expect(weeks).toHaveLength(13)
    const first = screen.getByRole('button', { name: /Week of 7 Dec: ₹1,50,000 at risk, 1 batches/ })
    expect(first).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getAllByRole('button', { name: /nothing at risk/ })).toHaveLength(11)
    await userEvent.click(first)
    expect(onSelect).toHaveBeenCalledWith('2026-12-07')

    rerender(<ExpiryHeatStrip items={items} startIso="2026-12-09" selected="2026-12-07" onSelect={onSelect} />)
    const selected = screen.getByRole('button', { pressed: true })
    await userEvent.click(selected)
    expect(onSelect).toHaveBeenLastCalledWith(null)
    // Text summary (never colour alone).
    expect(screen.getByText(/2 of 13 weeks have value at risk/)).toBeInTheDocument()
  })
})
