// Formatting helpers: INR with Indian digit grouping (12,34,567), numbers, days, dates, percents.
// All functions accept null/undefined and return an em dash for "no value".

export const DASH = '—'

type Num = number | null | undefined

function isNum(n: Num): n is number {
  return typeof n === 'number' && Number.isFinite(n)
}

const nfCache = new Map<string, Intl.NumberFormat>()
function nf(decimals: number, minDecimals = 0): Intl.NumberFormat {
  const key = `${decimals}:${minDecimals}`
  let f = nfCache.get(key)
  if (!f) {
    f = new Intl.NumberFormat('en-IN', { maximumFractionDigits: decimals, minimumFractionDigits: minDecimals })
    nfCache.set(key, f)
  }
  return f
}

/** 1234567 -> "12,34,567" (Indian grouping). */
export function formatNumber(n: Num, decimals = 0): string {
  if (!isNum(n)) return DASH
  return nf(decimals).format(n)
}

/** A chart tooltip value: a number, or a [low, high] band as "low–high"; anything else as text. */
export function formatTooltipValue(v: unknown, decimals = 0): string {
  if (Array.isArray(v)) return `${formatNumber(Number(v[0]), decimals)}–${formatNumber(Number(v[1]), decimals)}`
  if (typeof v === 'number') return formatNumber(v, decimals)
  return v === null || v === undefined ? DASH : String(v)
}

/**
 * INR with Indian grouping: 1234567 -> "₹12,34,567".
 * compact: 1234567 -> "₹12.3 L", 23400000 -> "₹2.3 Cr", 45600 -> "₹45,600".
 */
export function formatINR(n: Num, opts: { compact?: boolean; decimals?: number } = {}): string {
  if (!isNum(n)) return DASH
  const sign = n < 0 ? '-' : ''
  const v = Math.abs(n)
  if (opts.compact) {
    if (v >= 1e7) return `${sign}₹${nf(1).format(v / 1e7)} Cr`
    if (v >= 1e5) return `${sign}₹${nf(1).format(v / 1e5)} L`
  }
  return `${sign}₹${nf(opts.decimals ?? 0).format(v)}`
}

/** True while the UI language is Tamil. i18n mirrors the language to <html lang>, and every component
 * that renders these strings re-renders on a language change (useTranslation), so no import of i18n here. */
function isTamil(): boolean {
  return typeof document !== 'undefined' && document.documentElement.lang === 'ta'
}

/** "day"/"days" in the UI language. */
function dayWord(v: number): string {
  if (isTamil()) return v === 1 ? 'நாள்' : 'நாட்கள்'
  return v === 1 ? 'day' : 'days'
}

/** Days with one decimal below 10: 4.24 -> "4.2 days", 1 -> "1 day", 23.6 -> "24 days". */
export function formatDays(n: Num, opts: { short?: boolean } = {}): string {
  if (!isNum(n)) return DASH
  const v = Math.abs(n) < 10 ? Math.round(n * 10) / 10 : Math.round(n)
  if (opts.short) return `${formatNumber(v, 1)} ${isTamil() ? 'நா' : 'd'}`
  return `${formatNumber(v, 1)} ${dayWord(v)}`
}

/** P10–P90 day range: (3, 4, 6) -> "3–6 days". Null bounds mean "beyond the horizon". */
export function formatDayRange(p10: Num, p90: Num, horizon = 60): string {
  if (!isNum(p10) && !isNum(p90)) return `> ${horizon} ${dayWord(horizon)}`
  const lo = isNum(p10) ? formatNumber(Math.round(p10)) : DASH
  const hi = isNum(p90) ? formatNumber(Math.round(p90)) : `${horizon}+`
  return lo === hi ? `${lo} ${dayWord(2)}` : `${lo}–${hi} ${dayWord(2)}`
}

/** 0.384 -> "38%" (input is a 0..1 share). */
export function formatPercent(p: Num, decimals = 0): string {
  if (!isNum(p)) return DASH
  return `${nf(decimals).format(p * 100)}%`
}

/** Signed percent from a percent value: 38 -> "+38%". */
export function formatSignedPercent(pct: Num, decimals = 0): string {
  if (!isNum(pct)) return DASH
  return `${pct > 0 ? '+' : ''}${nf(decimals).format(pct)}%`
}

/** Count units that take a plural "s" in English (Tamil and mass units such as "ml" are unchanged). */
// 'inhaler' is the seed's unit for salbutamol ("7 inhalers").
const COUNT_UNITS = new Set([
  'tablet',
  'capsule',
  'ampoule',
  'vial',
  'sachet',
  'bottle',
  'tube',
  'strip',
  'pack',
  'dose',
  'inhaler',
])

/**
 * Unit word for a count, in the UI language (default: the current <html lang>, which i18n mirrors):
 * ("capsule", 16) -> "capsules", ("capsule", 1) -> "capsule", ("ml", 5) -> "ml". Tamil is unchanged.
 */
export function unitLabel(unit: string | null | undefined, n: Num, lang?: string): string {
  if (!unit) return ''
  const l = lang ?? (isTamil() ? 'ta' : 'en')
  if (l !== 'en' || n === 1) return unit
  const base = unit.toLowerCase()
  return COUNT_UNITS.has(base) ? `${unit}s` : unit
}

/** Quantity with unit: (1200, "tablet") -> "1,200 tablets"; (1, "vial") -> "1 vial". */
export function formatQty(n: Num, unit?: string | null): string {
  if (!isNum(n)) return DASH
  return unit ? `${formatNumber(n)} ${unitLabel(unit, n)}` : formatNumber(n)
}

function localeFor(lang?: string): string {
  if (lang === 'ta') return 'ta-IN'
  if (lang === 'hi') return 'hi-IN'
  return 'en-IN'
}

/** Parse an ISO date ("2026-12-09") or timestamp safely (dates are calendar dates, no TZ shift). */
export function parseIsoDate(iso: string): Date {
  return /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T00:00:00Z`) : new Date(iso)
}

/** "2026-12-09" -> "9 Dec 2026". */
export function formatDate(iso: string | null | undefined, lang?: string): string {
  if (!iso) return DASH
  const d = parseIsoDate(iso)
  if (Number.isNaN(d.getTime())) return iso
  return new Intl.DateTimeFormat(localeFor(lang), {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(d)
}

/** "2026-12-09" -> "9 Dec". */
export function formatShortDate(iso: string | null | undefined, lang?: string): string {
  if (!iso) return DASH
  const d = parseIsoDate(iso)
  if (Number.isNaN(d.getTime())) return iso
  return new Intl.DateTimeFormat(localeFor(lang), { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(d)
}

/** Real timestamps (audit log): "9 Dec 2026, 10:42". Shown in the viewer's local time. */
export function formatDateTime(ts: string | null | undefined, lang?: string): string {
  if (!ts) return DASH
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ts
  return new Intl.DateTimeFormat(localeFor(lang), {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(d)
}

/** Whole days from `fromIso` to `toIso` (calendar dates). */
export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((parseIsoDate(toIso).getTime() - parseIsoDate(fromIso).getTime()) / 86_400_000)
}

/** Relative to the simulated "today": "today", "in 4 days", "3 days ago". */
export function formatRelativeDays(iso: string | null | undefined, simToday: string | null | undefined): string {
  if (!iso || !simToday) return DASH
  const d = daysBetween(simToday, iso)
  if (isTamil()) {
    if (d === 0) return 'இன்று'
    if (d === 1) return 'நாளை'
    if (d === -1) return 'நேற்று'
    return d > 0 ? `${d} நாட்களில்` : `${-d} நாட்களுக்கு முன்`
  }
  if (d === 0) return 'today'
  if (d === 1) return 'tomorrow'
  if (d === -1) return 'yesterday'
  return d > 0 ? `in ${d} days` : `${-d} days ago`
}

/** Travel time: 75 -> "1 h 15 min". */
export function formatMinutes(min: Num): string {
  if (!isNum(min)) return DASH
  const m = Math.round(min)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const r = m % 60
  return r ? `${h} h ${r} min` : `${h} h`
}

/** Distance: 18.24 -> "18.2 km". */
export function formatKm(km: Num): string {
  if (!isNum(km)) return DASH
  return `${formatNumber(km, km < 10 ? 1 : 0)} km`
}
