// Calendar-date helpers for ISO YYYY-MM-DD simulated dates (UTC, no timezone drift).

/** "2026-12-09" + 3 -> "2026-12-12". */
export function addDaysIso(iso: string, days: number): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return iso
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

/** Whole days from a to b (b - a). */
export function diffDaysIso(a: string, b: string): number {
  const da = Date.parse(`${a.slice(0, 10)}T00:00:00Z`)
  const db = Date.parse(`${b.slice(0, 10)}T00:00:00Z`)
  return Math.round((db - da) / 86_400_000)
}
