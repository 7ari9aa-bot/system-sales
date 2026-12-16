// UX-pass Part 1 (Worker A): pricing bidi, plain-Arabic marketing terms,
// first-paint font loading. Each assertion fails on the base commit.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { formatMarketPrice } from '@/lib/markets'
import { planDisplayName } from './Pricing.jsx'
import { PLAN_CODES, planDisplayName as wizardPlanDisplayName } from '@/lib/planCatalogue'

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8')
const pricingSrc = read('./Pricing.jsx')
const fihristSrc = read('../Fihrist.jsx')
const sharedContent = read('../../content/shared.js')
const solutions = read('../../lib/solutions-content.js')
const indexCss = read('../../index.css')
const indexHtml = read('../../../index.html')

describe('pricing numbers cannot read reversed in Arabic (finding 1)', () => {
  it('formatMarketPrice isolates the amount+symbol as one bidi unit', () => {
    const ar = formatMarketPrice(590, 'eg', 'ar')
    // RLI..PDI around the whole price: neighbouring Arabic text (شهرياً)
    // can never merge into the number run and flip its reading order.
    expect(ar.startsWith('\u2067')).toBe(true)
    expect(ar.endsWith('\u2069')).toBe(true)
    // Latin numerals are the product rule (ar-EG-u-nu-latn since 0486040a);
    // the isolate, not the digit set, is what this finding pins.
    expect(ar).toContain('590')
    expect(ar).toContain('ج.م')
    const annual = formatMarketPrice(501.5, 'eg', 'ar')
    expect(annual).toContain('501.50')
    const en = formatMarketPrice(590, 'eg', 'en')
    expect(en.startsWith('\u2066')).toBe(true)
    expect(en).toContain('590')
  })

  it('the price row follows the page language, not the LTR app shell', () => {
    expect(indexCss).toMatch(/\.app\[data-lang="ar"\] \.price\{direction:rtl\}/)
    expect(pricingSrc).toMatch(/<bdi className="price-value">/)
    // Arabic-Indic glyphs must come from a font that has them.
    expect(indexCss).toMatch(/\.price\{[^}]*IBM Plex Sans Arabic/)
  })
})

describe('plain Arabic on the marketing surface (finding 10)', () => {
  it('plan names render in Arabic on the Arabic pricing page', () => {
    expect(planDisplayName({ code: 'starter', name: 'Starter' }, 'ar')).toBe('البداية')
    expect(planDisplayName({ code: 'basic', name: 'Basic' }, 'ar')).toBe('الأساسية')
    expect(planDisplayName({ code: 'pro', name: 'Pro' }, 'ar')).toBe('الاحترافية')
    expect(planDisplayName({ code: 'business', name: 'Business' }, 'ar')).toBe('الأعمال')
    expect(planDisplayName({ code: 'enterprise', name: 'Enterprise' }, 'ar')).toBe('الشركات الكبيرة')
    expect(planDisplayName({ code: 'pro', name: 'Pro' }, 'en')).toBe('Pro')
    // Unknown future plan: fall back to the catalogue name, never blank.
    expect(planDisplayName({ code: 'new', name: 'New' }, 'ar')).toBe('New')
    expect(pricingSrc).toMatch(/planDisplayName\(plan, locale\)/)
    // One Arabic name per plan across pricing page and signup wizard.
    for (const code of PLAN_CODES) {
      expect(planDisplayName({ code, name: code }, 'ar')).toBe(wizardPlanDisplayName(code, 'ar'))
    }
  })

  it('no raw English tech terms in Arabic marketing copy', () => {
    expect(sharedContent).not.toContain('(Row Level Security)')
    expect(fihristSrc).not.toContain("label: c('AI', 'AI')")
    expect(solutions).not.toContain("kicker: c('مساعد AI'")
    expect(solutions).not.toContain("kicker: c('CRM للمتاجر'")
    expect(solutions).toContain('إدارة علاقات العملاء')
  })
})

describe('first paint is not blocked by a font @import chain (finding 11)', () => {
  it('index.css has no Google Fonts @import (it serialised behind the CSS)', () => {
    expect(indexCss).not.toMatch(/@import url\(['"]https:\/\/fonts\.googleapis\.com/)
  })

  it('index.html loads every used family in one stylesheet link, incl. Inter', () => {
    // Speed round 2: the stylesheet loads async from the boot script with
    // an identical <noscript> fallback — one unique URL, two mentions.
    const links = [...new Set(indexHtml.match(/fonts\.googleapis\.com\/css2\?[^"']+/g) || [])]
    expect(links).toHaveLength(1)
    expect(links[0]).toContain('family=Inter')
    expect(links[0]).toContain('IBM+Plex+Sans+Arabic')
    expect(links[0]).toContain('Space+Grotesk')
    // DM Sans was requested but used by no font-family anywhere.
    expect(links[0]).not.toContain('DM+Sans')
  })
})

describe('landing RTL order (review2-a)', () => {
  it('steps, cards and before/after flow right-to-left in Arabic', () => {
    expect(indexCss).toMatch(/\.app\[data-lang="ar"\] :is\(\.workflow,\.scn-grid,\.scn-tabs,\.feature-grid,\.audience-grid,\.ba-grid\) \{ direction: rtl; \}/)
  })
  it('before/after warning uses the Arabic question mark in Arabic', () => {
    expect(fihristSrc).toContain("locale === 'ar' ? '؟' : '?'")
  })
})
