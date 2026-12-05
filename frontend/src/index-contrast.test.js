// @vitest-environment node
// WCAG AA guard for the marketing design system (F12/F13).
//
// The light-mode `.principle-card` sits on `--teal-dark` (#3b5347) but used to
// inherit dark ink/muted/teal text: 1.87:1 / 1.30:1 / 1.43:1, far below the
// 4.5:1 AA minimum for normal text. The fix pins light text colours on the
// card (the same pattern `.price-card.featured` already used). These tests
// fail if anyone drops the light colours or swaps in a darker one, and they
// pin the other dark marketing surfaces that were audited at the same time.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

// Read the stylesheet as text: Vitest empties CSS imports, so `?raw` cannot
// be trusted here.
const css = readFileSync(new URL('./index.css', import.meta.url), 'utf8')

// WCAG 2.2 relative luminance + contrast ratio (SC 1.4.3, AA: 4.5:1 normal text).
function luminance(hex) {
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  const linear = (c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  const [lr, lg, lb] = [r, g, b].map(linear)
  return 0.2126 * lr + 0.7152 * lg + 0.0722 * lb
}

function contrast(fg, bg) {
  const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a)
  return (hi + 0.05) / (lo + 0.05)
}

const TEAL_DARK = '3b5347'

describe('principle-card contrast (F12)', () => {
  it('sets light text on the dark card, like .price-card.featured does', () => {
    expect(css).toMatch(/\.principle-card\{[^}]*color:#fff/)
    expect(css).toMatch(/\.principle-card h3\{color:#fff\}/)
    expect(css).toMatch(/\.principle-card \.workflow-step\{color:#fff\}/)
    expect(css).toMatch(/\.principle-card \.step-number\{color:#A8D8C0\}/)
    expect(css).toMatch(/\.principle-card \.step-desc\{color:#C6D9D4\}/)
  })

  it.each([
    ['step title', 'FFFFFF', 8.35],
    ['step number', 'A8D8C0', 5.27],
    ['step description', 'C6D9D4', 5.68],
  ])('%s text on --teal-dark is at least 4.5:1 (measured %s)', (_label, fg) => {
    expect(contrast(fg, TEAL_DARK)).toBeGreaterThanOrEqual(4.5)
  })

  it('does not use the old dark tokens inside the card', () => {
    // #83C7A6 (the featured price-card *icon* colour) is only 4.25:1 as text,
    // so it must never be the step-number text colour.
    expect(css).not.toMatch(/\.principle-card \.step-number\{color:#83C7A6\}/)
  })
})

describe('other dark marketing surfaces keep light text', () => {
  it.each([
    ['section-proof heading', 'FFFFFF', TEAL_DARK],
    ['section-proof body', 'C6D9D4', TEAL_DARK],
    ['section-proof badge', 'e9c4ae', TEAL_DARK],
    ['final-cta heading', 'FFFFFF', TEAL_DARK],
    ['footer body', 'A1A1AA', '0A0B0C'],
    ['footer brand', 'EDEDED', '0A0B0C'],
    ['primary button', 'FFFFFF', '4f6b5e'],
  ])('%s is at least 4.5:1', (_label, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5)
  })

  it('section-proof no longer carries the dead var(--teal) background (3.97:1 trap)', () => {
    expect(css).not.toMatch(/\.section-proof\{background:var\(--teal\)/)
  })
})

describe('workflow stacks vertically on phones (F13)', () => {
  it('stacks the 5 steps in a column under 720px', () => {
    expect(css).toMatch(
      /@media\(max-width:720px\)\{[\s\S]*?\.workflow\{[^}]*flex-direction:column/
    )
  })

  it('is a single column, not 3-across, at 360px (<=600px)', () => {
    expect(css).toMatch(
      /\.workflow \{ display: grid; grid-template-columns: minmax\(0, 1fr\)/
    )
    expect(css).not.toMatch(
      /\.workflow \{ display: grid; grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/
    )
  })
})
