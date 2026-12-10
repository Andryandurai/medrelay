// Documented OFFLINE evaluation of the copilot's parser (not live data): docs/depth/copilot.md sections 5.2-5.4,
// measured on the seed on 9 Dec 2026 by the builder and an independent adversarial reviewer. No API endpoint serves
// these numbers, so the panel shows them only in its "Method notes", labelled as offline measurements with their source.
// If the copilot is re-evaluated, update this object and the doc together.
export const COPILOT_EVAL = {
  date: '2026-12-09',
  /** DEV + HELDOUT labelled questions, written in the same style as the examples (in-distribution). */
  inDistribution: { n: 90, intentAccuracy: 0.978 },
  /** Blind paraphrases written by the reviewer after the fixes were frozen, measured once. */
  blind: { n: 37, correct: 25, intentAccuracy: 0.676 },
  /** Blind clinical paraphrases refused by the keyword detector. */
  clinicalBlind: { n: 6, refused: 2 },
} as const
