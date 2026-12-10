import { describe, expect, it } from 'vitest'
import { safeInternalPath } from './safePath'

describe('safeInternalPath', () => {
  it.each(['/', '/transfers', '/medicine/1/7?x=1', '/redistribution?proposal=4#checks'])(
    'keeps the app path %s',
    (p) => {
      expect(safeInternalPath(p)).toBe(p)
    },
  )

  it.each([
    ['protocol-relative', '//evil.com'],
    ['backslash', '/\\evil.com'],
    ['tab', '/\t/evil.com'],
    ['newline', '/\n/evil.com'],
    ['DEL', '/\u007f/evil.com'],
    ['absolute URL', 'https://evil.com'],
    ['javascript URL', 'javascript:alert(1)'],
    ['relative path', 'transfers'],
    ['empty string', ''],
  ])('rejects a %s', (_, p) => {
    expect(safeInternalPath(p)).toBeNull()
  })

  it('rejects values that are not strings', () => {
    expect(safeInternalPath(null)).toBeNull()
    expect(safeInternalPath(undefined)).toBeNull()
    expect(safeInternalPath(42)).toBeNull()
  })
})
