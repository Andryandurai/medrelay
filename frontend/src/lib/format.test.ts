import { describe, expect, it } from 'vitest'
import {
  DASH,
  daysBetween,
  formatDate,
  formatDayRange,
  formatDays,
  formatINR,
  formatMinutes,
  formatNumber,
  formatPercent,
  formatRelativeDays,
  formatQty,
  formatTooltipValue,
  unitLabel,
} from './format'

describe('format helpers', () => {
  it('formats INR with Indian digit grouping', () => {
    expect(formatINR(1234567)).toBe('₹12,34,567')
    expect(formatINR(999)).toBe('₹999')
    expect(formatINR(-45600)).toBe('-₹45,600')
    expect(formatINR(1234567, { compact: true })).toBe('₹12.3 L')
    expect(formatINR(23400000, { compact: true })).toBe('₹2.3 Cr')
    expect(formatINR(null)).toBe(DASH)
  })
  it('formats numbers', () => {
    expect(formatNumber(1234567)).toBe('12,34,567')
    expect(formatNumber(3.14159, 2)).toBe('3.14')
    expect(formatNumber(undefined)).toBe(DASH)
    expect(formatNumber(Number.NaN)).toBe(DASH)
  })
  it('formats chart tooltip values: numbers, [low, high] bands and the rest', () => {
    expect(formatTooltipValue(1234.4)).toBe('1,234')
    expect(formatTooltipValue(3.14159, 2)).toBe('3.14')
    expect(formatTooltipValue([1.234, 5.678], 2)).toBe('1.23–5.68')
    expect(formatTooltipValue([12, 30])).toBe('12–30')
    expect(formatTooltipValue('n/a')).toBe('n/a')
    expect(formatTooltipValue(null)).toBe(DASH)
    expect(formatTooltipValue(undefined)).toBe(DASH)
  })
  it('formats days', () => {
    expect(formatDays(4.24)).toBe('4.2 days')
    expect(formatDays(1)).toBe('1 day')
    expect(formatDays(23.6)).toBe('24 days')
    expect(formatDays(null)).toBe(DASH)
    expect(formatDayRange(3, 6)).toBe('3–6 days')
    expect(formatDayRange(null, null)).toBe('> 60 days')
  })
  it('formats days in Tamil when the UI language is Tamil', () => {
    const prev = document.documentElement.lang
    document.documentElement.lang = 'ta'
    try {
      expect(formatDays(1)).toBe('1 நாள்')
      expect(formatDays(24)).toBe('24 நாட்கள்')
      expect(formatDayRange(3, 6)).toBe('3–6 நாட்கள்')
      expect(formatRelativeDays('2026-12-13', '2026-12-09')).toBe('4 நாட்களில்')
    } finally {
      document.documentElement.lang = prev
    }
  })
  it('formats dates without timezone shifts', () => {
    expect(formatDate('2026-12-09')).toBe('9 Dec 2026')
    expect(formatDate(null)).toBe(DASH)
    expect(daysBetween('2026-12-09', '2026-12-16')).toBe(7)
  })
  it('formats percents and minutes', () => {
    expect(formatPercent(0.384)).toBe('38%')
    expect(formatMinutes(75)).toBe('1 h 15 min')
    expect(formatMinutes(40)).toBe('40 min')
  })
})

describe('unitLabel', () => {
  it('pluralises English count units only', () => {
    expect(unitLabel('capsule', 16, 'en')).toBe('capsules')
    expect(unitLabel('capsule', 1, 'en')).toBe('capsule')
    expect(unitLabel('ml', 5, 'en')).toBe('ml')
    expect(unitLabel('inhaler', 7, 'en')).toBe('inhalers')
    expect(unitLabel('vial', 3, 'ta')).toBe('vial')
    expect(unitLabel(null, 3)).toBe('')
    expect(formatQty(16, 'capsule')).toBe('16 capsules')
  })
})
