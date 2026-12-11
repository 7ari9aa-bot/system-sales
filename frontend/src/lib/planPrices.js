/**
 * Monthly plan prices for the signup / new-app screens, from the same
 * public catalogue the pricing page renders (GET /public/markets/{country}).
 *
 * Why: choosing a plan (or creating a second app that will be billed
 * separately) without seeing its price is a billing surprise. The price
 * shown here is the catalogue's own monthly price for the shop's country —
 * never a hardcoded fallback, which is how stale prices get sold. When the
 * catalogue cannot be read, callers say so and link to /pricing instead of
 * inventing a number.
 */
import { publicApi } from "@/lib/api";

const CURRENCY_LABEL = { EGP: "ج.م", SAR: "ر.س" };

/** "499 ج.م / شهرياً" for a catalogue price row, or null when unknown. */
export function formatMonthlyPrice(price, currency, locale = "ar") {
  if (price == null || !Number.isFinite(Number(price))) return null;
  const amount = Number(price);
  if (amount === 0) return locale === "en" ? "Free" : "مجاناً";
  const label = locale === "en" ? currency || "" : CURRENCY_LABEL[currency] || currency || "";
  const shown = Number.isInteger(amount) ? String(amount) : amount.toFixed(2);
  return locale === "en"
    ? `\u2066${shown}\u00A0\u2067${label}\u2069\u2069 / month`
    : `\u2066${shown}\u00A0\u2067${label}\u2069\u2069 / شهرياً`;
}

/**
 * { [planCode]: { monthly, custom, currency } } for a country, or null
 * when the catalogue is unreachable. `monthly` is null for custom-priced
 * plans (contact sales) and for plans with no monthly row.
 */
export async function fetchPlanPrices(country, apiFn = publicApi) {
  const code = String(country || "").toUpperCase();
  if (!/^[A-Z]{2}$/.test(code)) return null;
  try {
    const data = await apiFn(`/public/markets/${code}`, { method: "GET" });
    const plans = Array.isArray(data?.plans) ? data.plans : null;
    if (!plans) return null;
    const currency = data?.currency || (code === "SA" ? "SAR" : "EGP");
    const out = {};
    for (const plan of plans) {
      if (!plan?.code) continue;
      const month = (plan.prices || []).find((p) => p.interval === "month");
      out[plan.code] = {
        monthly: month ? Number(month.price) : null,
        custom: Boolean(plan.custom_price),
        currency,
      };
    }
    return out;
  } catch {
    return null;
  }
}

/** The price line for one plan card, in the owner's words. */
export function planPriceLine(prices, planCode, locale = "ar") {
  const row = prices?.[planCode];
  if (!row) return null;
  if (row.custom) return locale === "en" ? "Custom price — via Sales" : "سعر مخصص — عبر المبيعات";
  return formatMonthlyPrice(row.monthly, row.currency, locale);
}
