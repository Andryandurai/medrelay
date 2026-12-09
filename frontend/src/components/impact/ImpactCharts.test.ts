import { describe, expect, it } from 'vitest'
import { shortPolicyName } from './ImpactCharts'

describe('shortPolicyName', () => {
  it('drops the parenthesised description so the axis label fits', () => {
    expect(shortPolicyName('Reactive (order when empty, no transfers)')).toBe('Reactive')
    expect(shortPolicyName('Static max-min (no forecasting, no transfers)')).toBe('Static max-min')
    expect(shortPolicyName('MedRelay (forecast, transfers, then procurement)')).toBe('MedRelay')
  })
  it('keeps names without a description, and never returns an empty label', () => {
    expect(shortPolicyName('MedRelay')).toBe('MedRelay')
    expect(shortPolicyName('(only a description)')).toBe('(only a description)')
  })
})
