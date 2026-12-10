import { describe, expect, it } from 'vitest'
import type { ImpactOut } from '@/api/types'
import { bestPolicies, changeVsReactive, formatKpi } from './kpis'

const k = (stockout_days: number, service_level: number, transfers: number) => ({
  stockout_days,
  unmet_units: 0,
  units_expired: 0,
  value_wasted_inr: 0,
  transfers,
  transport_cost_inr: 0,
  service_level,
})

const policies: ImpactOut['policies'] = [
  { key: 'REACTIVE', name: 'Reactive', kpis: k(40, 0.9, 0) },
  { key: 'STATIC_MAXMIN', name: 'Static max-min', kpis: k(25, 0.94, 0) },
  { key: 'MEDRELAY', name: 'MedRelay', kpis: k(4, 0.99, 12) },
]

describe('impact KPI helpers', () => {
  it('picks the best policy by direction and skips neutral KPIs', () => {
    expect(bestPolicies(policies, 'stockout_days', 'lower')).toEqual(['MEDRELAY'])
    expect(bestPolicies(policies, 'service_level', 'higher')).toEqual(['MEDRELAY'])
    expect(bestPolicies(policies, 'transfers', 'neutral')).toEqual([])
    // all tied -> no winner
    expect(bestPolicies(policies, 'unmet_units', 'lower')).toEqual([])
  })

  it('computes the change vs the reactive policy', () => {
    expect(changeVsReactive(policies, 'stockout_days')).toBeCloseTo(-0.9)
    expect(changeVsReactive(policies, 'transfers')).toBeNull() // reactive is 0
  })

  it('formats money, shares and counts', () => {
    expect(formatKpi('value_wasted_inr', 123456)).toBe('₹1,23,456')
    expect(formatKpi('service_level', 0.985)).toBe('98.5%')
    expect(formatKpi('service_level', 98.5)).toBe('98.5%')
    // two decimals: a 99.97% replication never reads as 100%
    expect(formatKpi('service_level', 0.9997)).toBe('99.97%')
    expect(formatKpi('stockout_days', 1200)).toBe('1,200')
    expect(formatKpi('stockout_days', null)).toBe('—')
  })
})
