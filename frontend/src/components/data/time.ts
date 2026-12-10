// The backend stores audit and upload timestamps as naive UTC ("2026-12-09T17:10:02.43"). `new Date()` would read
// such a string as local time (5.5 h early in IST), so mark it as UTC before formatting. Strings that already carry
// a zone (Z or +hh:mm) and plain dates are returned unchanged.
export function utcTs(ts: string | null | undefined): string | null {
  if (!ts) return null
  return /T\d{2}:\d{2}/.test(ts) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(ts) ? `${ts}Z` : ts
}
