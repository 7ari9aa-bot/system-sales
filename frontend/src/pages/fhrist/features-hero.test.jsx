// Round-2 S3 + S4: the Features hero "steps" are categories, not a
// sequence — they rendered numbered 01-05, implying an order that does
// not exist. They now render unnumbered via the Workflow `numbered`
// prop (default true, so every other page is untouched). S4: the
// dangling pronoun in the follow-up card — "التي يحددها" had no clear
// subject (EN says "you set"); it is now "التي تحددها".
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8')

const features = read('./Features.jsx')
const shared = read('../../components/fihrist/Shared.jsx')

describe('Features hero categories are not a numbered sequence', () => {
  it('passes numbered={false} to the hero', () => {
    expect(features).toContain('numbered={false}')
  })

  it('Workflow supports unnumbered rendering without changing the default', () => {
    expect(shared).toMatch(/numbered = true/)
    expect(shared).toContain('{numbered && <span className="step-number">')
    expect(shared).toContain('{numbered && i < steps.length - 1 && <span className="step-line" />}')
    // Threaded through both wrappers so the prop reaches Workflow.
    expect(shared).toMatch(/PrincipleCard\(\{[^}]*numbered = true[^}]*\}\)/)
    expect(shared).toMatch(/DetailHero\(\{[^}]*numbered = true[^}]*\}\)/)
    expect(shared).toContain('numbered={numbered}')
  })

  it('fixes the dangling pronoun in the follow-up card', () => {
    expect(features).toContain('التذكيرات التي تحددها')
    expect(features).not.toContain('التذكيرات التي يحددها')
  })
})
