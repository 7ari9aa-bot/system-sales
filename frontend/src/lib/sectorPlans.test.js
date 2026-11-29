import { describe, expect, it } from 'vitest'
import { planNote, planPriceLine, planTierItems, planTiersFromCatalog } from './sectorPlans'

const catalog = {
  application_key: 'apparel',
  note_ar: 'الأسعار المؤقتة.',
  note_en: 'Temporary prices.',
  tiers: [
    {
      code: 'starter',
      name: 'Free',
      price: 0,
      currency: 'EGP',
      interval: 'month',
      trial_days: null,
      limits: { max_users: 3, ai_agents: 1, branches: 1 },
      modules: [
        { key: 'catalog', title_ar: 'المنتجات والتصنيفات', title_en: 'Catalog & Products' },
        { key: 'customers', title_ar: 'العملاء', title_en: 'Customers' },
      ],
    },
    {
      code: 'pro',
      name: 'Pro',
      price: 1500,
      currency: 'EGP',
      interval: 'month',
      trial_days: 14,
      limits: { max_users: 15 },
      modules: [{ key: 'purchasing', title_ar: 'المشتريات والموردون', title_en: 'Purchasing' }],
    },
  ],
}

describe('sector plan catalog', () => {
  it('says a free tier and a trial in words, not in invented copy', () => {
    expect(planPriceLine(catalog.tiers[0], 'ar')).toBe('بدون مقابل')
    expect(planPriceLine(catalog.tiers[1], 'ar')).toBe('14 يوم تجربة')
    expect(planPriceLine(catalog.tiers[1], 'en')).toBe('14-day trial')
    expect(planPriceLine({ price: 900, currency: 'EGP' }, 'ar')).toBe('900 EGP')
  })

  it('lists the limits and the modules the backend sent, and nothing else', () => {
    expect(planTierItems(catalog.tiers[0], 'ar')).toEqual([
      'حتى 3 مستخدم',
      '1 وكيل ذكي',
      '1 فرع',
      'المنتجات والتصنيفات',
      'العملاء',
    ])
    expect(planTierItems(catalog.tiers[0], 'en')).toContain('Up to 3 users')
  })

  it('draws the tiers in the order the server sent them', () => {
    const tiers = planTiersFromCatalog(catalog, 'ar')
    expect(tiers.map((tier) => tier.code)).toEqual(['starter', 'pro'])
    expect(tiers[1].items).toEqual(['حتى 15 مستخدم', 'المشتريات والموردون'])
  })

  it('has nothing to say when the server has not answered', () => {
    expect(planTiersFromCatalog(null, 'ar')).toEqual([])
    expect(planTiersFromCatalog({}, 'ar')).toEqual([])
    expect(planNote(null, 'ar')).toBe('')
    expect(planNote(catalog, 'en')).toBe('Temporary prices.')
  })
})
