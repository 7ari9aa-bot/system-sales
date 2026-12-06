// Pricing page contract (F1-F6): the live page renders only what the
// backend catalogue returns — no hardcoded fallback plans, no hardcoded
// prices, billing intervals come from the API, and Enterprise is a
// contact-sales plan, never a 0.0 price.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { featureBullets, formatCount } from './Pricing.jsx'

const src = readFileSync(new URL('./Pricing.jsx', import.meta.url), 'utf8')

describe('pricing page renders only the API catalogue', () => {
  it('has no hardcoded fallback plans (fails on base: 3 literal plans + FX ratio)', () => {
    // Base (main) rendered `marketData?.plans || [...]` — three literal
    // plans with hardcoded prices (1500/3500 via a 0.08 EGP->SAR ratio)
    // whenever the API was slow or offline, so the page sold prices the
    // API never returned. The fix renders nothing until the catalogue
    // arrives (skeleton, then the API plans) and surfaces a load error
    // with a retry instead of silently selling fallback prices.
    expect(src).toMatch(/const plans = marketData\?\.plans \|\| \[\]/)
    expect(src).not.toMatch(/priceRatio/)
    expect(src).not.toMatch(/code: 'starter'/)
    expect(src).not.toMatch(/Math\.round\(1500|Math\.round\(3500/)
    expect(src).not.toMatch(/Default plans if API is loading or offline/)
    expect(src).toMatch(/loadError/)
    expect(src).not.toMatch(/FALLBACK_PLANS|fallbackPlans/)
  })

  it('fetches the public catalogue per country', () => {
    expect(src).toMatch(/\/api\/v1\/public\/markets\//)
  })

  it('uses API intervals for billing and hides the annual toggle without year prices', () => {
    expect(src).toMatch(/interval === 'year'/)
    expect(src).toMatch(/hasYearlyPrices/)
  })

  it('treats custom-price (Enterprise) plans as contact sales, never 0.0', () => {
    expect(src).toMatch(/custom_price/)
    expect(src).toMatch(/\/contact-sales/)
    expect(src).not.toMatch(/price === 0/)
  })
})

describe('featureBullets', () => {
  const ar = 'ar'

  it('renders known dict keys and skips unknown ones', () => {
    const bullets = featureBullets(
      { max_users: 5, ai_agents: 2, channels: ['whatsapp', 'instagram'], gateways: 9, custom: true },
      ar,
    )
    expect(bullets).toHaveLength(3)
    expect(bullets.join(' ')).toContain('5 مستخدمين')
    // 2 uses the Arabic dual, so no numeral "2" appears in the bullet.
    expect(bullets.join(' ')).toContain('مساعدا ذكاء اصطناعي')
    expect(bullets.join(' ')).toContain('واتساب')
  })

  it('uses correct Arabic number grammar for users and AI agents (B4)', () => {
    // 1: singular + "واحد"; 3-10: plural; 11+: singular accusative.
    expect(featureBullets({ max_users: 1 }, ar)).toEqual(['مستخدم واحد'])
    expect(featureBullets({ max_users: 3 }, ar)).toEqual(['3 مستخدمين'])
    expect(featureBullets({ max_users: 5 }, ar)).toEqual(['5 مستخدمين'])
    expect(featureBullets({ max_users: 15 }, ar)).toEqual(['15 مستخدمًا'])
    expect(featureBullets({ max_users: 40 }, ar)).toEqual(['40 مستخدمًا'])
    expect(featureBullets({ ai_agents: 1 }, ar)).toEqual(['مساعد ذكاء اصطناعي واحد'])
    expect(featureBullets({ ai_agents: 3 }, ar)).toEqual(['3 مساعدي ذكاء اصطناعي'])
    expect(featureBullets({ ai_agents: 5 }, ar)).toEqual(['5 مساعدي ذكاء اصطناعي'])
    expect(featureBullets({ ai_agents: 15 }, ar)).toEqual(['15 مساعد ذكاء اصطناعي'])
    expect(featureBullets({ ai_agents: 40 }, ar)).toEqual(['40 مساعد ذكاء اصطناعي'])
    // English: 1 singular, anything else plural (was "1 AI Agents").
    expect(featureBullets({ max_users: 1 }, 'en')).toEqual(['1 Team Member'])
    expect(featureBullets({ max_users: 15 }, 'en')).toEqual(['15 Team Members'])
    expect(featureBullets({ ai_agents: 1 }, 'en')).toEqual(['1 AI Agent'])
    expect(featureBullets({ ai_agents: 40 }, 'en')).toEqual(['40 AI Agents'])
  })

  it('formatCount covers the dual and the 10/11 boundary', () => {
    const users = { one: 'مستخدم واحد', two: 'مستخدمان', few: 'مستخدمين', many: 'مستخدمًا' }
    const en = { one: 'Team Member', other: 'Team Members' }
    expect(formatCount(2, users, en, ar)).toBe('مستخدمان')
    expect(formatCount(10, users, en, ar)).toBe('10 مستخدمين')
    expect(formatCount(11, users, en, ar)).toBe('11 مستخدمًا')
    expect(formatCount(2, users, en, 'en')).toBe('2 Team Members')
  })

  it('renders null as unlimited and * as all channels', () => {
    const bullets = featureBullets({ max_users: null, channels: '*' }, ar)
    expect(bullets).toHaveLength(2)
    expect(bullets.join(' ')).toMatch(/بلا حد/)
    expect(bullets.join(' ')).toMatch(/جميع قنوات التواصل/)
  })

  it('returns no bullets for empty or missing features', () => {
    expect(featureBullets({}, ar)).toEqual([])
    expect(featureBullets(null, ar)).toEqual([])
  })
})
