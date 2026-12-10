// safeInternalPath: accept only same-origin app paths ("/transfers", "/medicine/1/7?x=1") from untrusted input such as
// ?next= or a copilot card link. Browsers treat "\" like "/" and drop tabs and newlines, so "/\evil.com" and
// "/<tab>/evil.com" would leave the site; any backslash or control character is rejected.
export function safeInternalPath(link: unknown): string | null {
  if (typeof link !== 'string' || !link.startsWith('/') || link.startsWith('//')) return null
  for (const ch of link) if (ch === '\\' || ch < ' ' || ch === '\u007f') return null
  return link
}
