// The copilot's offline evaluation numbers are the only measured values in the UI that no endpoint serves
// (evaluation.ts). This test pins them to their source, docs/engines/copilot.md, so a re-evaluation that updates one
// and not the other fails CI instead of drifting silently.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { COPILOT_EVAL } from './evaluation'

const doc = readFileSync(resolve(__dirname, '../../../../docs/engines/copilot.md'), 'utf8')

describe('copilot evaluation numbers match docs/engines/copilot.md', () => {
  it('in-distribution accuracy (All row of section 5.2)', () => {
    const { n, intentAccuracy } = COPILOT_EVAL.inDistribution
    expect(doc).toMatch(new RegExp(`\\| All \\| ${n} \\| \\*\\*${intentAccuracy.toFixed(3)}\\*\\*`))
  })

  it('blind reviewer paraphrases (REVIEW row)', () => {
    const { n, correct, intentAccuracy } = COPILOT_EVAL.blind
    expect(correct / n).toBeCloseTo(intentAccuracy, 3)
    expect(doc).toContain(`**${intentAccuracy.toFixed(3)}** (${correct}/${n},`)
  })

  it('blind clinical refusals', () => {
    const { n, refused } = COPILOT_EVAL.clinicalBlind
    expect(doc).toContain(`**${refused} / ${n}**`)
    expect(doc).toContain(`${refused} of ${n} blind clinical paraphrases refused`)
  })
})
