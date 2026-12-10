// Automated accessibility check (axe-core through @axe-core/playwright) against the REAL backend + built SPA:
// the login page and every navigation route (plus a facility, a medicine detail, the 404 page and, for the
// pharmacist, the no-access page), for the admin and for Pharmacist A, in the light and dark themes, in English
// and Tamil. Each page must have zero
// WCAG 2.0, 2.1 and 2.2 level A and AA violations. Simulated data only; starts from POST /sim/reset.
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { API, apiToken, auth, loginFast, resetDemo, settle } from './helpers'

const WCAG_A_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22a', 'wcag22aa']

type Theme = 'light' | 'dark'
type Lang = 'en' | 'ta'
type Ref = { id: number; label: string | null }

const VARIANTS: { theme: Theme; lang: Lang }[] = [
  { theme: 'light', lang: 'en' },
  { theme: 'dark', lang: 'en' },
  { theme: 'light', lang: 'ta' },
  { theme: 'dark', lang: 'ta' },
]

const NAV_ROUTES = [
  '/',
  '/availability',
  '/expiry',
  '/time-machine',
  '/redistribution',
  '/transfers',
  '/procurement',
  '/impact',
  '/models',
  '/methodology',
]
const ADMIN_ONLY = ['/data', '/audit', '/settings']
const NO_ACCESS = ['/audit'] // a pharmacist sees the no-access page here

/** Theme and language are read from localStorage before the SPA starts (the same keys the app persists). */
async function usePreferences(page: Page, theme: Theme, lang: Lang): Promise<void> {
  await page.emulateMedia({ reducedMotion: 'reduce' }) // stable rendering: no chart or drawer animations
  await page.addInitScript(
    ([t, l]) => {
      localStorage.setItem('medrelay-ui', JSON.stringify({ state: { theme: t, sidebarCollapsed: false }, version: 0 }))
      localStorage.setItem('medrelay-lang', l)
    },
    [theme, lang] as const,
  )
}

/** The WCAG A/AA violations on the current page, one readable line per rule. */
async function violations(page: Page, where: string): Promise<string[]> {
  const result = await new AxeBuilder({ page }).withTags(WCAG_A_AA).analyze()
  return result.violations.map((v) => {
    const nodes = v.nodes
      .slice(0, 4)
      .map((n) => n.target.join(' '))
      .join(' | ')
    return `${where} :: ${v.id} (${v.impact}, ${v.nodes.length} node(s)) ${nodes}`
  })
}

async function detailRoutes(request: APIRequestContext): Promise<string[]> {
  const token = await apiToken(request, 'admin@medrelay.demo')
  const get = async (url: string) =>
    (await (await request.get(`${API}${url}`, { headers: auth(token) })).json()) as Ref[]
  const A = (await get('/facilities')).find((f) => f.label === 'A')!
  const X = (await get('/medicines')).find((m) => m.label === 'X')!
  return [`/facilities/${A.id}`, `/medicine/${A.id}/${X.id}`, '/no-such-page']
}

async function sweep(page: Page, paths: string[], lang: Lang, tag: string): Promise<string[]> {
  const found: string[] = []
  for (const p of paths) {
    await page.goto(p)
    await expect(page.locator('html')).toHaveAttribute('lang', lang)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeAttached()
    await settle(page)
    found.push(...(await violations(page, `${tag} ${p}`)))
  }
  return found
}

test.beforeAll(async ({ request }) => {
  await resetDemo(request)
})

for (const { theme, lang } of VARIANTS) {
  test(`login page: no WCAG A/AA violations (${theme}, ${lang})`, async ({ page }) => {
    await usePreferences(page, theme, lang)
    await page.goto('/login')
    await expect(page.locator('html')).toHaveAttribute('lang', lang)
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible()
    await settle(page)
    const found = await violations(page, `login ${theme} ${lang}`)
    expect(found, found.join('\n')).toEqual([])
  })
}

for (const [email, role, extra] of [
  ['admin@medrelay.demo', 'admin', ADMIN_ONLY],
  ['pharmacist.a@medrelay.demo', 'pharmacist A', NO_ACCESS],
] as const) {
  for (const { theme, lang } of VARIANTS) {
    test(`${role}: every route has no WCAG A/AA violations (${theme}, ${lang})`, async ({ page, request }) => {
      test.setTimeout(300_000)
      await usePreferences(page, theme, lang)
      await loginFast(page, request, email, '/')
      const paths = [...NAV_ROUTES, ...extra, ...(await detailRoutes(request))]
      const found = await sweep(page, paths, lang, `${role} ${theme} ${lang}`)
      expect(found, found.join('\n')).toEqual([])
    })
  }
}
