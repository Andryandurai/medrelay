// Formula: renders one plain-text formula from GET /methodology readably, without a math package: Greek letter
// names become letters (alpha -> α, tau -> τ, Phi -> Φ ...), sqrt( -> √(, <= >= != -> ≤ ≥ ≠, -> becomes →, "sum"
// becomes Σ, ^2 / ^-1 become superscripts and short _x / _{...} suffixes become subscripts. The exact API string
// is kept in an sr-only span, so screen readers read the original text; the prettified copy is aria-hidden.
// Props: text (string). Exported for tests: prettifyFormula(text) -> (string | {sub|sup: string})[].
import { Fragment } from 'react'

const GREEK: Record<string, string> = {
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  delta: 'δ',
  lambda: 'λ',
  sigma: 'σ',
  mu: 'μ',
  tau: 'τ',
  phi: 'φ',
  Phi: 'Φ',
  pi: 'π',
}

export type FormulaPart = string | { sub: string } | { sup: string }

export function prettifyFormula(text: string): FormulaPart[] {
  const s = text
    .replace(/\b(alpha|beta|gamma|delta|lambda|sigma|mu|tau|phi|Phi|pi)(?=\b|_)/g, (m) => GREEK[m] ?? m)
    .replace(/\bsqrt\(/g, '√(')
    .replace(/<=/g, '≤')
    .replace(/>=/g, '≥')
    .replace(/!=/g, '≠')
    .replace(/->/g, '→')
    .replace(/\bsum(?=[_\s|(])/g, 'Σ')
  // ^-1 / ^2 / ^(...) superscripts and _x / _{...} subscripts.
  const parts: FormulaPart[] = []
  const re = /\^(\{[^}]+\}|-?[0-9]+|[A-Za-z])|_(\{[^}]+\}|[A-Za-z0-9α-ωΑ-Ω]{1,3}(?![A-Za-z0-9_α-ωΑ-Ω]))/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(s)) !== null) {
    if (m.index > last) parts.push(s.slice(last, m.index))
    const raw = (m[1] ?? m[2] ?? '').replace(/^\{|\}$/g, '')
    parts.push(m[1] !== undefined ? { sup: raw } : { sub: raw })
    last = m.index + m[0].length
  }
  if (last < s.length) parts.push(s.slice(last))
  return parts
}

export function Formula({ text }: { text: string }) {
  const parts = prettifyFormula(text)
  return (
    <code className="block rounded-md bg-surface-2 px-3 py-2 font-mono text-[13px] leading-6 break-words whitespace-pre-wrap text-ink">
      <span className="sr-only">{text}</span>
      <span aria-hidden>
        {parts.map((p, i) =>
          typeof p === 'string' ? (
            <Fragment key={i}>{p}</Fragment>
          ) : 'sub' in p ? (
            <sub key={i} className="text-[0.75em]">
              {p.sub}
            </sub>
          ) : (
            <sup key={i} className="text-[0.75em]">
              {p.sup}
            </sup>
          ),
        )}
      </span>
    </code>
  )
}
