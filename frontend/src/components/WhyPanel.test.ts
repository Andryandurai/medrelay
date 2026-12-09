import { describe, expect, it } from 'vitest'
import type { AlertOut } from '@/api/types'
import { alertHref } from './layout/AlertsBell'
import { actionHref } from './WhyPanel'
import { briefingHref } from './command/BriefingCard'

const a = (type: string, target_id: string | null) => ({ type, label: '', target_id })

describe('in-app links for backend action types', () => {
  it('maps every recommended-action type the backend sends', () => {
    expect(actionHref(a('OPEN_PROPOSAL', '3'))).toBe('/redistribution?proposal=3')
    expect(actionHref(a('FIND_STOCK', '7'))).toBe('/availability?medicine=7')
    expect(actionHref(a('OPEN_FORECAST', '2/3'))).toBe('/medicine/2/3')
    expect(actionHref(a('OPEN_FORECAST', 'bad'))).toBeNull()
    expect(actionHref(a('OPEN_EXPIRY', '57'))).toBe('/expiry?item=57')
    expect(actionHref(a('OPEN_EXPIRY', null))).toBe('/expiry')
    expect(actionHref(a('OPEN_PROCUREMENT', '1'))).toBe('/procurement')
    expect(actionHref(a('OPEN_RISK', '112'))).toBeNull()
  })

  it('opens the exact expiry row from briefing items and alerts', () => {
    const fac = { id: 4, code: 'F4', name: 'Facility', label: null }
    expect(briefingHref({ facility: fac, medicine: null, action: { type: 'OPEN_EXPIRY', id: '9', label: '' } })).toBe(
      '/expiry?facility_id=4&item=9',
    )
    const alert = { subject_type: 'expiry', subject_id: '12', facility: null, medicine: null } as unknown as AlertOut
    expect(alertHref(alert)).toBe('/expiry?item=12')
  })
})
