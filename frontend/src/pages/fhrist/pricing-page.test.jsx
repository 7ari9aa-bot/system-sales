// Pricing page contract (F1-F6): the live page renders only what the
// backend catalogue returns — no hardcoded fallback plans, no hardcoded
// prices, billing intervals come from the API, and Enterprise is a
// contact-sales plan, never a 0.0 price.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { featureBullets } from './Pricing.jsx'

const src = readFileSync(new URL('./Pricing.jsx', import.meta.url), 'utf8')

describe('pricing page renders only the API catalogue', () => {
  it('has no hardcoded fallback plans', () => {
    expect(src).not.toMatch(/FALLBACK_PLANS|fallbackPlans/)
    // Plans start empty (loading skeleton), never as a literal list.
    expect(src).toMatch(/useState\(null\)/)
    expect(src).not.toMatch(/setPlans\(\[/)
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
    expect(bullets.join(' ')).toContain('5')
    expect(bullets.join(' ')).toContain('2')
    expect(bullets.join(' ')).toContain('واتساب')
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
