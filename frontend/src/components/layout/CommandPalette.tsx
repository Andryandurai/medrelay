// CommandPalette (Ctrl K / Cmd K): jump to pages, Scenario 0 pairs ("Facility A × Medicine X"), facilities and
// medicines, or run a preference action (guided demo, time machine, language, theme). Mounted once in AppShell.
// Open it from anywhere with Ctrl/Cmd+K (ignored while another modal dialog is open), from the TopBar trigger or
// the Help menu: usePalette.getState().setOpen(true). Sources are cached hooks only (GET /facilities,
// GET /medicines); pages are filtered by permission. Mutations (advance a day, switch role) stay out of it.
// Matching: lowercase + NFKD; every query token must prefix a word of the label or keywords (keywords hold the
// English label in Tamil UI, codes and the A/B/C and X/Y/Z labels); ranked exact prefix > word prefix > contains;
// at most 8 per group and 30 in all. An empty query shows the last 5 picks (localStorage 'mr-palette-recent').
// A11y: combobox input + listbox with options (aria-activedescendant); ↑/↓ wrap, Home/End, Enter runs, Esc closes
// and returns focus.
// Copilot: any typed query also offers a last group "Ask" with 'Ask MedRelay: "<query>"', which opens the copilot
// drawer with that question (useCopilot.openWith); the empty palette lists "Ask MedRelay a question" under Actions.
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { create } from 'zustand'
import {
  Building2,
  CalendarClock,
  Languages,
  MessageSquareText,
  Moon,
  Pill,
  PlayCircle,
  Search,
  Sun,
} from 'lucide-react'
import { useFacilities, useMedicines } from '@/api/hooks'
import { canSeeNavItem, NAV } from '@/app/nav'
import i18n, { setLanguage } from '@/i18n'
import { useAuth } from '@/stores/auth'
import { useCopilot } from '@/stores/copilot'
import { useTour } from '@/stores/tour'
import { useUi } from '@/stores/ui'
import { cn } from '@/lib/utils'
import { RiskChip } from '../RiskChip'
import { useModal } from '../ui/dialog'

export const usePalette = create<{ open: boolean; setOpen: (open: boolean) => void }>()((set) => ({
  open: false,
  setOpen: (open) => set({ open }),
}))

const RECENT_KEY = 'mr-palette-recent'

type Item = {
  id: string
  group: 'recent' | 'scenario0' | 'pages' | 'facilities' | 'medicines' | 'actions' | 'ask'
  label: string
  sub?: ReactNode
  keywords: string
  icon?: ReactNode
  lang?: string
  run: () => void
}

export function normalise(s: string): string {
  return s
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
}

function words(s: string): string[] {
  return normalise(s)
    .split(/[\s·×/,.()\-:]+/)
    .filter(Boolean)
}

/** 0 = exact prefix, 1 = every token prefixes a word, 2 = contains; null = no match. */
export function matchScore(query: string, label: string, keywords = ''): number | null {
  const q = normalise(query).trim()
  if (!q) return 2
  const l = normalise(label)
  if (l.startsWith(q)) return 0
  const ws = words(`${label} ${keywords}`)
  const tokens = q.split(/\s+/).filter(Boolean)
  if (tokens.every((tk) => ws.some((w) => w.startsWith(tk)))) return 1
  if (`${l} ${normalise(keywords)}`.includes(q)) return 2
  return null
}

function readRecent(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(RECENT_KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string').slice(0, 5) : []
  } catch {
    return []
  }
}

function pushRecent(id: string) {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify([id, ...readRecent().filter((x) => x !== id)].slice(0, 5)))
  } catch {
    /* ignore */
  }
}

export function CommandPalette() {
  const open = usePalette((s) => s.open)
  const setOpen = usePalette((s) => s.setOpen)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'k') return
      const isOpen = usePalette.getState().open
      if (!isOpen && document.querySelector('[role="dialog"][aria-modal="true"]')) return
      e.preventDefault()
      setOpen(!isOpen)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [setOpen])
  return open ? <PalettePanel onClose={() => setOpen(false)} /> : null
}

function PalettePanel({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const user = useAuth((s) => s.user)
  const theme = useUi((s) => s.theme)
  const toggleTheme = useUi((s) => s.toggleTheme)
  const startTour = useTour((s) => s.start)
  const facilities = useFacilities()
  const medicines = useMedicines()
  const panelRef = useModal(true, onClose)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const optId = (i: number) => `${listId}-o${i}`
  const listRef = useRef<HTMLDivElement>(null)
  const isTa = i18n.language === 'ta'
  const en = (key: string) => (isTa ? ` ${i18n.t(key, { lng: 'en' })}` : '')

  const all = useMemo<Item[]>(() => {
    const go = (to: string) => () => navigate(to)
    const items: Item[] = []
    const fac = facilities.data ?? []
    const meds = medicines.data ?? []
    // Scenario 0 pairs
    const lf = fac.filter((f) => f.label).sort((a, b) => String(a.label).localeCompare(String(b.label)))
    const lm = meds.filter((m) => m.label).sort((a, b) => String(a.label).localeCompare(String(b.label)))
    for (const f of lf)
      for (const m of lm)
        items.push({
          id: `pair:${f.id}:${m.id}`,
          group: 'scenario0',
          label: t('palette.pair', { f: f.label, m: m.label }),
          sub: `${f.name} · ${m.generic_name || m.name}`,
          keywords: `${f.label} ${m.label} ${f.label}${m.label} facility medicine ${f.name} ${m.generic_name ?? ''} ${m.name}`,
          icon: <Pill className="size-4" aria-hidden />,
          run: go(`/medicine/${f.id}/${m.id}`),
        })
    // Pages
    for (const g of NAV)
      for (const n of g.items) {
        if (!canSeeNavItem(user, n)) continue
        items.push({
          id: `page:${n.to}`,
          group: 'pages',
          label: t(n.labelKey),
          keywords: `${en(n.labelKey)} ${n.to.replace(/[/-]/g, ' ')}`,
          icon: <n.icon className="size-4" aria-hidden />,
          run: go(n.to),
        })
      }
    // Facilities
    for (const f of fac)
      items.push({
        id: `fac:${f.id}`,
        group: 'facilities',
        label: f.name,
        sub: (
          <span className="inline-flex items-center gap-2">
            <span>{f.type}</span>
            <RiskChip level={f.worst_level} size="sm" />
          </span>
        ),
        keywords: `${f.code} ${f.label ? `${f.label} facility ${f.label}` : ''} ${f.type} ${f.block ?? ''}`,
        icon: <Building2 className="size-4" aria-hidden />,
        run: go(`/facilities/${f.id}`),
      })
    // Medicines
    for (const m of meds)
      items.push({
        id: `med:${m.id}`,
        group: 'medicines',
        label: m.display_name || m.name,
        sub: t('palette.findStock'),
        keywords: `${m.name} ${m.generic_name ?? ''} ${m.code ?? ''} ${m.label ? `${m.label} medicine ${m.label}` : ''}`,
        icon: <Pill className="size-4" aria-hidden />,
        run: go(`/availability?medicine=${m.id}`),
      })
    // Actions (no mutations)
    items.push(
      {
        id: 'act:ask',
        group: 'actions',
        label: t('copilotLauncher.paletteOpen'),
        keywords: `${en('copilotLauncher.paletteOpen')} copilot ask question help`,
        icon: <MessageSquareText className="size-4" aria-hidden />,
        run: () => useCopilot.getState().openWith(),
      },
      {
        id: 'act:tour',
        group: 'actions',
        label: t('palette.tour'),
        keywords: `${en('palette.tour')} help guide`,
        icon: <PlayCircle className="size-4" aria-hidden />,
        run: () => startTour(),
      },
      {
        id: 'act:time',
        group: 'actions',
        label: t('palette.timeMachine'),
        keywords: `${en('palette.timeMachine')} scenario lab sim`,
        icon: <CalendarClock className="size-4" aria-hidden />,
        run: go('/time-machine'),
      },
      {
        id: 'act:lang',
        group: 'actions',
        label: t('palette.switchLang'),
        keywords: 'language tamil english mozhi',
        icon: <Languages className="size-4" aria-hidden />,
        run: () => void setLanguage(isTa ? 'en' : 'ta'),
      },
      {
        id: 'act:theme',
        group: 'actions',
        label: theme === 'dark' ? t('palette.themeLight') : t('palette.themeDark'),
        sub: t('palette.preferences'),
        keywords: 'theme dark light mode',
        icon: theme === 'dark' ? <Sun className="size-4" aria-hidden /> : <Moon className="size-4" aria-hidden />,
        run: () => toggleTheme(),
      },
    )
    return items
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `en` is rebuilt each render from `isTa`; `navigate` and the store actions are stable
  }, [facilities.data, medicines.data, user, theme, isTa, t])

  const shown = useMemo<Item[]>(() => {
    const q = query.trim()
    if (!q) {
      const byId = new Map(all.map((i) => [i.id, i]))
      const recent = readRecent()
        .map((id) => byId.get(id))
        .filter((i): i is Item => !!i)
        .map((i) => ({ ...i, group: 'recent' as const }))
      const rest = all.filter((i) => i.group === 'pages' || i.group === 'actions')
      return [...recent, ...rest].slice(0, 30)
    }
    const order: Item['group'][] = ['scenario0', 'pages', 'facilities', 'medicines', 'actions']
    const out: Item[] = []
    for (const g of order) {
      const scored = all
        .filter((i) => i.group === g)
        .map((i, idx) => ({ i, idx, s: matchScore(q, i.label, i.keywords) }))
        .filter((x) => x.s !== null && x.s < 2 + (q.length >= 3 ? 1 : 0))
        .sort((a, b) => (a.s as number) - (b.s as number) || a.idx - b.idx)
        .slice(0, 8)
      out.push(...scored.map((x) => x.i))
    }
    // Last: ask the copilot the typed text (never displaces the best page/entity match at the top).
    const ask: Item = {
      id: 'ask:query',
      group: 'ask',
      label: t('copilotLauncher.paletteAsk', { q: q.slice(0, 120) }),
      sub: t('copilotLauncher.paletteAskSub'),
      keywords: '',
      icon: <MessageSquareText className="size-4" aria-hidden />,
      run: () => useCopilot.getState().openWith(q),
    }
    return [...out.slice(0, 29), ask]
  }, [all, query, t])

  useEffect(() => setActive(0), [query])
  useEffect(() => {
    document.getElementById(optId(active))?.scrollIntoView?.({ block: 'nearest' })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `optId` is rebuilt each render from the stable `listId`
  }, [active])

  const run = (item: Item | undefined) => {
    if (!item) return
    if (item.group !== 'ask') pushRecent(item.id)
    onClose()
    item.run()
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    const n = shown.length
    if (!n) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => (a + 1) % n)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => (a - 1 + n) % n)
    } else if (e.key === 'Home') {
      e.preventDefault()
      setActive(0)
    } else if (e.key === 'End') {
      e.preventDefault()
      setActive(n - 1)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      run(shown[active])
    }
  }

  const groups: { key: Item['group']; items: { item: Item; index: number }[] }[] = []
  shown.forEach((item, index) => {
    const last = groups[groups.length - 1]
    if (last && last.key === item.group) last.items.push({ item, index })
    else groups.push({ key: item.group, items: [{ item, index }] })
  })

  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-center px-[4vw]">
      <div className="absolute inset-0 animate-fade-in bg-overlay" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={t('palette.open')}
        tabIndex={-1}
        className="mr-palette relative mt-[12vh] flex h-fit max-h-[76vh] w-[min(640px,92vw)] flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-pop"
      >
        <div className="flex items-center gap-2 border-b border-line px-4">
          <Search className="size-5 shrink-0 text-subtle" aria-hidden />
          <input
            data-autofocus
            role="combobox"
            aria-expanded={shown.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={shown.length ? optId(active) : undefined}
            aria-label={t('palette.placeholder')}
            placeholder={t('palette.placeholder')}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            className="h-12 w-full bg-transparent text-base text-ink outline-none placeholder:text-subtle"
          />
          <kbd className="hidden rounded border border-line-strong px-1.5 text-[11px] font-semibold text-muted sm:inline">
            Esc
          </kbd>
        </div>
        <div
          ref={listRef}
          id={listId}
          role="listbox"
          aria-label={t('palette.open')}
          className="max-h-[60vh] overflow-auto py-2"
        >
          {shown.length === 0 && <p className="px-4 py-6 text-center text-sm text-muted">{t('palette.noResults')}</p>}
          {groups.map((g, gi) => (
            <div key={`${g.key}-${gi}`} role="group" aria-labelledby={`${listId}-g${gi}`}>
              <p
                id={`${listId}-g${gi}`}
                className="px-4 pt-2 pb-1 text-[11px] font-semibold tracking-wider text-subtle uppercase"
              >
                {t(`palette.${g.key}`)}
              </p>
              {g.items.map(({ item, index }) => (
                // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/interactive-supports-focus -- options are driven by the search input (arrow keys, Enter, aria-activedescendant)
                <div
                  key={item.id}
                  id={optId(index)}
                  role="option"
                  aria-selected={index === active}
                  onMouseMove={() => setActive(index)}
                  onClick={() => run(item)}
                  className={cn(
                    'mx-2 flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-3 text-sm',
                    index === active ? 'bg-brand-soft text-brand-ink' : 'text-ink',
                  )}
                >
                  <span className={cn('shrink-0', index === active ? 'text-brand-ink' : 'text-subtle')}>
                    {item.icon}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{item.label}</span>
                    {item.sub && <span className="block truncate text-xs text-muted">{item.sub}</span>}
                  </span>
                </div>
              ))}
            </div>
          ))}
        </div>
        <p className="border-t border-line px-4 py-2 text-xs text-subtle">{t('palette.hint')}</p>
      </div>
    </div>,
    document.body,
  )
}
