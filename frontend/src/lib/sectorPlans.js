/**
 * The plans a sector application actually sells, read from the backend.
 *
 * The page used to carry its own two tiers in `sector-apps.js`, so it could promise a module
 * the signup never installs. Now it reads `/public/applications/{key}/plans`, which answers
 * from the same specs `provision_signup` writes and from the manifest modules the sector's
 * entitlements turn on. Nothing here decides what a plan contains: it only says it in words.
 */
import { API_PREFIX } from '@/lib/api'

const LIMIT_LABELS = {
  max_users: { ar: (n) => `حتى ${n} مستخدم`, en: (n) => `Up to ${n} users` },
  ai_agents: { ar: (n) => `${n} وكيل ذكي`, en: (n) => `${n} AI agent${n === 1 ? '' : 's'}` },
  branches: { ar: (n) => `${n} فرع`, en: (n) => `${n} branch${n === 1 ? '' : 'es'}` },
}

const pick = (value, locale) => (value && typeof value === 'object' ? value[locale] || value.ar : value)

/** The price line: free is said in words, a trial says its days, anything else its money. */
export function planPriceLine(tier, locale) {
  if (tier.trial_days) {
    return locale === 'en' ? `${tier.trial_days}-day trial` : `${tier.trial_days} يوم تجربة`
  }
  if (!tier.price) return locale === 'en' ? 'Free' : 'بدون مقابل'
  return `${tier.price} ${tier.currency}`
}

/** What a tier turns on: its limits in words, then the modules the backend says it includes. */
export function planTierItems(tier, locale) {
  const limits = Object.entries(tier.limits || {})
    .filter(([key, value]) => LIMIT_LABELS[key] && typeof value === 'number')
    .map(([key, value]) => LIMIT_LABELS[key][locale === 'en' ? 'en' : 'ar'](value))
  const modules = (tier.modules || []).map((module) => pick(module, locale) || module.title_ar || module.title_en)
  return [...limits, ...modules]
}

/** The catalog as the page draws it, in the order the backend sent it. */
export function planTiersFromCatalog(catalog, locale) {
  if (!catalog || !Array.isArray(catalog.tiers)) return []
  return catalog.tiers.map((tier) => ({
    code: tier.code,
    name: tier.name,
    price: planPriceLine(tier, locale),
    items: planTierItems(tier, locale),
  }))
}

/** The one-sentence note the backend sends with the catalog. */
export function planNote(catalog, locale) {
  if (!catalog) return ''
  return locale === 'en' ? catalog.note_en || '' : catalog.note_ar || ''
}

/** Fetch the catalog for an application; a failure is an empty answer, never invented tiers. */
export async function fetchSectorPlans(applicationKey, { signal } = {}) {
  const response = await fetch(
    `${API_PREFIX}/public/applications/${encodeURIComponent(applicationKey)}/plans`,
    { signal },
  )
  if (!response.ok) return null
  return response.json()
}
