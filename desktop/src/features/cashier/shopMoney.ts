import { formatMoney } from '@/shared/money'
import type { Platform } from '@/platform'

/**
 * The shop's money facts, from the shop — never from this build.
 *
 * Currency is the tenant's trading currency (tenants.currency, carried on
 * the session from /auth/me). Tax is the shop's own settings
 * (catalog.default_tax_rate + einvoice.prices_include_vat via
 * /settings/effective). The cashier used to hardwire SAR and a 15% VAT
 * split, so an Egyptian shop's till printed Saudi riyals and a tax figure
 * nobody configured. When a fact is unknown here, it stays unknown: amounts
 * print without a currency sign and no tax split is shown, rather than a
 * confident invention. The server remains the authority on the sale total.
 */
export interface ShopMoney {
  readonly currency: string | null
  /** Percent as a decimal string ("14", "15", "0"), null when unknown. */
  readonly taxRatePercent: string | null
  readonly pricesIncludeTax: boolean | null
}

export const UNKNOWN_SHOP_MONEY: ShopMoney = {
  currency: null,
  taxRatePercent: null,
  pricesIncludeTax: null,
}

interface ResolvedSetting {
  readonly value?: unknown
}

export async function loadShopMoney(platform: Platform): Promise<ShopMoney> {
  const session = await platform.auth.getSession()
  const currency = session?.tenant?.currency?.trim().toUpperCase() || null
  let taxRatePercent: string | null = null
  let pricesIncludeTax: boolean | null = null
  try {
    const res = await platform.http.request<Record<string, ResolvedSetting>>(
      'settings/effective?keys=catalog.default_tax_rate,einvoice.prices_include_vat',
    )
    const rate = res?.['catalog.default_tax_rate']?.value
    if (typeof rate === 'number' && Number.isFinite(rate) && rate >= 0 && rate <= 100) {
      taxRatePercent = String(rate)
    } else if (typeof rate === 'string' && /^\d+(\.\d+)?$/.test(rate.trim())) {
      taxRatePercent = rate.trim()
    }
    const included = res?.['einvoice.prices_include_vat']?.value
    if (typeof included === 'boolean') pricesIncludeTax = included
  } catch {
    // Offline or no settings permission: tax stays unknown, the till says
    // so, and the server still computes the real total at sale time.
  }
  return { currency, taxRatePercent, pricesIncludeTax }
}

/** Format cents in the shop currency, or as a bare amount when unknown. */
export function formatShopCents(cents: bigint, shop: ShopMoney): string {
  const sign = cents < 0n ? '-' : ''
  const abs = cents < 0n ? -cents : cents
  const value = `${abs / 100n}.${(abs % 100n).toString().padStart(2, '0')}`
  if (!shop.currency) return `${sign}${value}`
  try {
    const locale = shop.currency === 'EGP' ? 'ar-EG' : shop.currency === 'SAR' ? 'ar-SA' : 'ar'
    return `${sign}${formatMoney(value, { locale, currency: shop.currency })}`
  } catch {
    return `${sign}${value} ${shop.currency}`
  }
}

export function formatShopPrice(price: string, shop: ShopMoney): string {
  if (!shop.currency) return price
  try {
    const locale = shop.currency === 'EGP' ? 'ar-EG' : shop.currency === 'SAR' ? 'ar-SA' : 'ar'
    return formatMoney(price, { locale, currency: shop.currency })
  } catch {
    return `${price} ${shop.currency}`
  }
}

/**
 * Split a total into net + tax using the shop's rate, or null when the rate
 * or the inclusive/exclusive rule is unknown. BigInt cents throughout; the
 * rate is scaled to basis points so "14" and "7.5" both stay exact.
 */
export function taxSplit(
  totalCents: bigint,
  shop: ShopMoney,
): { ratePercent: string; taxCents: bigint; netCents: bigint; included: boolean } | null {
  if (shop.taxRatePercent === null || shop.pricesIncludeTax === null) return null
  const [intPart = '0', fracPart = ''] = shop.taxRatePercent.split('.')
  const basisPoints = BigInt(intPart) * 100n + BigInt((fracPart + '00').slice(0, 2))
  if (basisPoints === 0n) {
    return { ratePercent: shop.taxRatePercent, taxCents: 0n, netCents: totalCents, included: shop.pricesIncludeTax }
  }
  if (shop.pricesIncludeTax) {
    const taxCents = (totalCents * basisPoints) / (10000n + basisPoints)
    return { ratePercent: shop.taxRatePercent, taxCents, netCents: totalCents - taxCents, included: true }
  }
  const taxCents = (totalCents * basisPoints) / 10000n
  return { ratePercent: shop.taxRatePercent, taxCents, netCents: totalCents, included: false }
}

export function centsToDecimal(cents: bigint): string {
  const sign = cents < 0n ? '-' : ''
  const abs = cents < 0n ? -cents : cents
  return `${sign}${abs / 100n}.${(abs % 100n).toString().padStart(2, '0')}`
}
