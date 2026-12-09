// @vitest-environment node
// WCAG AA guard for the marketing design system (F12/F13).
//
// The light-mode `.principle-card` sits on `--teal-dark` (#3b5347) but used to
// inherit dark ink/muted/teal text: 1.87:1 / 1.30:1 / 1.43:1, far below the
// 4.5:1 AA minimum for normal text. The fix pins light text colours on the
// card (the same pattern `.price-card.featured` already used). These tests
// fail if anyone drops the light colours or swaps in a darker one, and they
// pin the other dark marketing surfaces that were audited at the same time.
//
// The surface tests below read the colours OUT of the stylesheet and measure
// them: a hardcoded literal in the test would pass while the shipped CSS
// drifted, which is exactly what the old "other dark surfaces" block did.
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

// --teal-dark etc. live in :root; resolve var(--name) to its hex value.
function rootVars() {
  const root = css.match(/:root\{([^}]*)\}/)
  expect(root, ':root block with the design tokens must exist').not.toBeNull()
  const vars = {}
  for (const [, name, value] of root[1].matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})/g)) {
    vars[name] = value.slice(1)
  }
  return vars
}

const VARS = rootVars()

function resolve(value) {
  const m = value.match(/^var\(--([\w-]+)\)$/)
  if (m) {
    expect(VARS[m[1]], `--${m[1]} must be defined in :root`).toBeDefined()
    return VARS[m[1]]
  }
  const short = value.match(/^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$/)
  if (short) return `${short[1]}${short[1]}${short[2]}${short[2]}${short[3]}${short[3]}`.toUpperCase()
  const hex = value.match(/^#([0-9a-fA-F]{6})$/)
  expect(hex, `colour value ${value} must be a #rgb/#rrggbb hex or a var()`).not.toBeNull()
  return hex[1]
}

// Declarations of the first rule with exactly this selector, e.g.
// ruleProps('.btn-primary') -> { background: 'var(--teal)', color: '#fff' }.
// The selector must start a rule: start of file, or right after a closing
// `}`/`;` (plus any line break, since the file mixes minified runs with
// one-rule-per-line blocks). `.pricing-grid .price` never answers for
// `.price`, because the character before it is a space, not a rule boundary.
function ruleProps(selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const match = css.match(new RegExp(`(?:^|[;}]\\s*)${escaped}\\{([^}]*)\\}`))
  expect(match, `CSS rule ${selector} must exist`).not.toBeNull()
  const props = {}
  for (const decl of match[1].split(';')) {
    const [key, ...rest] = decl.split(':')
    if (key && rest.length) props[key.trim()] = rest.join(':').trim()
  }
  return props
}

function ruleColor(selector, prop = 'color') {
  const props = ruleProps(selector)
  expect(props[prop], `${selector} must declare ${prop}`).toBeDefined()
  return resolve(props[prop])
}

describe('principle-card contrast (F12)', () => {
  it('sets light text on the dark card, like .price-card.featured does', () => {
    expect(css).toMatch(/\.principle-card\{[^}]*color:#fff/)
    expect(css).toMatch(/\.principle-card h3\{color:#fff\}/)
    expect(css).toMatch(/\.principle-card \.workflow-step\{color:#fff\}/)
    expect(css).toMatch(/\.principle-card \.step-number\{color:#A8D8C0\}/)
  })

  it.each([
    ['step title', 'FFFFFF', 8.35],
    ['step number', 'A8D8C0', 5.27],
  ])('%s text on --teal-dark is at least 4.5:1 (measured %s)', (_label, fg) => {
    expect(contrast(fg, TEAL_DARK)).toBeGreaterThanOrEqual(4.5)
  })

  it('does not use the old dark tokens inside the card', () => {
    // #83C7A6 (the featured price-card *icon* colour) is only 4.25:1 as text,
    // so it must never be the step-number text colour.
    expect(css).not.toMatch(/\.principle-card \.step-number\{color:#83C7A6\}/)
  })

  it('demo-badge inside the card is light enough (B3: was #8c674f, 1.66:1)', () => {
    // Read from the stylesheet: the badge colour must be measured, not assumed.
    const fg = ruleColor('.principle-card .demo-badge')
    expect(contrast(fg, TEAL_DARK)).toBeGreaterThanOrEqual(4.5)
    // Dark mode: the card background is a gradient (#304139 -> #26332D) over
    // a #0A1A17 base, so the badge must pass on the lightest stop too.
    const darkFg = ruleColor('.app.theme-dark .principle-card .demo-badge')
    expect(contrast(darkFg, '304139')).toBeGreaterThanOrEqual(4.5)
    expect(contrast(darkFg, '0A1A17')).toBeGreaterThanOrEqual(4.5)
  })

  it('has no dead .step-desc rule: compact PrincipleCard never renders descs', () => {
    // Workflow renders <small class="step-desc"> only when !compact, and
    // PrincipleCard always passes compact — the scoped rule could never
    // apply, so it was dropped. The unscoped .step-desc rule (used by the
    // full Workflow on detail pages) must stay.
    expect(css).not.toMatch(/\.principle-card \.step-desc/)
    expect(css).toMatch(/\.step-desc\{display:block/)
  })
})

describe('other dark marketing surfaces keep light text', () => {
  // [label, foreground selector, background hex (or var name in :root)].
  // The foreground is read from the CSS rule; the background is the surface
  // the text sits on (.section-proof / .final-cta fade to --teal-dark, the
  // footer sits on #0A0B0C). A missing rule or colour fails the test.
  const surfaces = [
    ['section-proof heading', '.section-proof', 'teal-dark'],
    ['section-proof body', '.section-proof p', 'teal-dark'],
    ['section-proof badge', '.section-proof .demo-badge', 'teal-dark'],
    ['final-cta heading', '.final-cta h2', 'teal-dark'],
    ['footer body', '.site-footer', '0A0B0C'],
    ['footer brand', '.footer-brand-large span', '0A0B0C'],
    ['primary button', '.btn-primary', null],
  ]

  it.each(surfaces)('%s text is at least 4.5:1 against its surface', (_label, fgSelector, bgRef) => {
    const fg = ruleColor(fgSelector)
    let bg
    if (bgRef === null) {
      // .btn-primary carries its own background in the same rule; it must be
      // the base --teal (#4f6b5e), not the .final-cta override (#fff bg).
      bg = resolve(ruleProps(fgSelector).background)
      expect(bg).toBe('4f6b5e')
    } else if (/^[0-9a-fA-F]{6}$/.test(bgRef)) {
      bg = bgRef
    } else {
      bg = VARS[bgRef]
      expect(bg, `--${bgRef} must be defined in :root`).toBeDefined()
    }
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

describe('pricing grid wraps instead of overflowing (B3 follow-up)', () => {
  it('.price row wraps at 5-across', () => {
    expect(ruleProps('.price')['flex-wrap']).toBe('wrap')
  })
})

describe('marketing theme isolation: 4-combo matrix (fh_theme x html.dark)', () => {
  // The dashboard theme (html.dark) must never reach marketing text: the
  // .app root pins its own tokens in both marketing themes, so the pairs
  // below are the rendered pairs in ALL FOUR combinations — light fh with
  // html.dark was the shipped bug (near-white inherited foreground on the
  // light hero canvas, ~1.1:1).
  function blockProps(selector) {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const match = css.match(new RegExp(`(?:^|[;}\n]\\s*)${escaped}\\{([^}]*)\\}`))
    expect(match, `CSS rule ${selector} must exist`).not.toBeNull()
    const props = {}
    for (const decl of match[1].split(';')) {
      const [key, ...rest] = decl.split(':')
      if (key && rest.length) props[key.trim()] = rest.join(':').trim()
    }
    return props
  }
  const hexOf = (v) => v.replace('#', '')
  function hslToHex(triplet) {
    const [h, s, l] = triplet.split(/\s+/).map((x) => parseFloat(x))
    const a = (s / 100) * Math.min(l / 100, 1 - l / 100)
    const f = (n) => {
      const k = (n + h / 30) % 12
      const c = l / 100 - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))
      return Math.round(255 * c).toString(16).padStart(2, '0')
    }
    return `${f(0)}${f(8)}${f(4)}`
  }
  const light = blockProps('.app[data-theme]')
  // A later .app.theme-dark block re-palettes the marketing tokens
  // (charcoal-green); the effective ink/canvas are the LAST declarations.
  const darkBlocks = [...css.matchAll(/\.app\.theme-dark\s*\{([^}]*)\}/g)]
  const dark = { ...blockProps('.app.theme-dark') }
  for (const [, body] of darkBlocks) {
    for (const decl of body.split(';')) {
      const [key, ...rest] = decl.split(':')
      if (key && rest.length) dark[key.trim()] = rest.join(':').trim()
    }
  }

  it('light .app pins colour, background and scheme (never inherits body)', () => {
    expect(light.color).toBe('var(--ink)')
    expect(light.background).toBe('var(--canvas)')
    expect(light['color-scheme']).toBe('light')
    expect(dark.color).toBe('var(--ink)')
    expect(dark.background).toBe('var(--canvas)')
    expect(dark['color-scheme']).toBe('dark')
  })

  it.each([
    ['light ink on canvas (hero h1)', hexOf(light['--ink']), hexOf(light['--canvas'])],
    ['light muted on canvas', hexOf(light['--muted']), hexOf(light['--canvas'])],
    ['dark ink on canvas (hero h1)', hexOf(dark['--ink']), hexOf(dark['--canvas'])],
    ['dark muted on canvas', hexOf(dark['--muted']), hexOf(dark['--canvas'])],
    ['light dashboard-token fg on bg', hslToHex(light['--foreground']), hslToHex(light['--background'])],
    ['dark dashboard-token fg on bg', hslToHex(dark['--foreground']), hslToHex(dark['--background'])],
  ])('%s is at least 4.5:1', (_label, fg, bg) => {
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5)
  })

  it('hero h1 declares its colour instead of inheriting', () => {
    expect(css).toMatch(/\.app \.hero h1,\.app \.detail-hero h1\{color:var\(--ink\)\}/)
  })

  it('route shell never starts the hero at opacity 0 (LCP paints immediately)', () => {
    const routeIn = css.match(/@keyframes route-in\{([^}]*)\}/)
    expect(routeIn).not.toBeNull()
    expect(routeIn[1]).not.toMatch(/opacity/)
  })
})
