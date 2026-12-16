import { publicApi } from "@/lib/api";
import { formatMarketPrice, getMarket } from "@/lib/markets";

/**
 * The signup plan step's catalogue (UX-pass Part 1, finding 4).
 *
 * ONE source of truth: GET /public/markets/{country} — the same endpoint
 * the marketing pricing page renders (backend plan_copy.py owns the copy
 * and prices; the DB owns the live rows). The wizard used to hardcode
 * English plan names + one-line descriptions and show no price, limits or
 * trial at all, so the owner chose blind. Nothing price-like is hardcoded
 * here: when the catalogue cannot load, the step says so and offers a
 * retry + the pricing page instead of inventing numbers (the F1 rule).
 *
 * Prices are formatted with formatMarketPrice — the exact formatter the
 * marketing pricing page uses via CountryContext — so any numeral fix
 * there covers this step too.
 */

// The self-serve ladder + enterprise, in catalogue order. Only used to
// keep the step selectable while the catalogue loads/fails and to validate
// ?plan= deep links; display data always comes from the API.
export const PLAN_CODES = ["starter", "basic", "pro", "business", "enterprise"];

// Arabic-first display names (Salla/Zid pattern: the plan name itself is
// Arabic, not an English label with Arabic small print). The catalogue's
// English name stays as secondary text in the UI so it matches invoices
// and the pricing page.
const PLAN_NAMES = {
  starter: { ar: "البداية", en: "Starter" },
  basic: { ar: "الأساسية", en: "Basic" },
  pro: { ar: "الاحترافية", en: "Pro" },
  business: { ar: "الأعمال", en: "Business" },
  enterprise: { ar: "الشركات الكبيرة", en: "Enterprise" },
};

export function planDisplayName(code, locale) {
  return PLAN_NAMES[code]?.[locale === "en" ? "en" : "ar"] || code;
}

/** Display name for a subscription plan row ({code, name}): the Arabic
 * catalogue name for a known code, else the server's own name verbatim. */
export function planNameFor(plan, locale) {
  if (!plan) return "";
  const code = plan.code || String(plan.name || "").toLowerCase();
  return PLAN_NAMES[code] ? planDisplayName(code, locale) : plan.name || code;
}

export function planEnglishName(code) {
  return PLAN_NAMES[code]?.en || code;
}

// Free-trial length for a self-serve signup. The backend owns it
// (BillingService.start_trial days=14; plan_preview trial_days=14) and the
// public catalogue does not carry it, so it is restated here once and
// pinned to the backend default by planCatalogue.test.js.
export const TRIAL_DAYS = 14;

/** Fetch the plan catalogue for a shop country code ("EG", "SA", …). */
export async function fetchPlanCatalogue(countryCode) {
  const slug = String(countryCode || "EG").trim().toLowerCase();
  const data = await publicApi(`/public/markets/${slug}`, { method: "GET" });
  const plans = Array.isArray(data?.plans) ? data.plans.filter((p) => PLAN_CODES.includes(p?.code)) : [];
  if (plans.length === 0) throw new Error("plan catalogue empty");
  return plans;
}

export function monthlyPrice(plan) {
  const row = plan?.prices?.find((p) => p.interval === "month");
  return row ? Number(row.price) : null;
}

/** "٥٩٠ ج.م شهرياً" / "مجاناً" / "تواصل مع المبيعات" — never a fake 0. */
export function planPriceLabel(plan, { locale = "ar", country = "EG" } = {}) {
  const isAr = locale !== "en";
  if (plan?.custom_price) return isAr ? "تواصل مع المبيعات" : "Contact sales";
  const price = monthlyPrice(plan);
  if (price == null) return isAr ? "السعر في صفحة الأسعار" : "See the pricing page";
  if (price === 0) return isAr ? "مجاناً" : "Free";
  const formatted = formatMarketPrice(price, String(country).toLowerCase(), locale);
  return isAr ? `\u2067${formatted} شهرياً\u2069` : `\u2066${formatted} / month\u2069`;
}

const CHANNEL_LABELS = {
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  instagram: { ar: "إنستجرام", en: "Instagram" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
  telegram: { ar: "تيليجرام", en: "Telegram" },
  webchat: { ar: "محادثة الموقع", en: "Web chat" },
};

// Arabic count grammar, same rules the pricing page applies (B4):
// 1 singular+واحد, 2 dual, 3-10 plural, 11+ singular accusative.
function countAr(n, { one, two, few, many }) {
  if (n === 1) return one;
  if (n === 2) return two;
  if (n >= 3 && n <= 10) return `${n} ${few}`;
  return `${n} ${many}`;
}

/**
 * Key limits as plain bullets from the API feature dict (max_users /
 * ai_agents / channels; null = unlimited, "*" = every channel). Unknown
 * keys are entitlement internals and are skipped, never rendered.
 */
export function planLimitBullets(features, locale = "ar") {
  if (!features || typeof features !== "object" || Array.isArray(features)) return [];
  const isAr = locale !== "en";
  const bullets = [];
  if ("max_users" in features) {
    bullets.push(
      features.max_users == null
        ? isAr ? "مستخدمون بلا حد" : "Unlimited users"
        : isAr
          ? countAr(features.max_users, { one: "مستخدم واحد", two: "مستخدمان", few: "مستخدمين", many: "مستخدمًا" })
          : `${features.max_users} ${features.max_users === 1 ? "team member" : "team members"}`,
    );
  }
  if ("ai_agents" in features) {
    bullets.push(
      features.ai_agents == null
        ? isAr ? "مساعدو ذكاء اصطناعي بلا حد" : "Unlimited AI agents"
        : isAr
          ? countAr(features.ai_agents, { one: "مساعد ذكاء اصطناعي واحد", two: "مساعدا ذكاء اصطناعي", few: "مساعدي ذكاء اصطناعي", many: "مساعد ذكاء اصطناعي" })
          : `${features.ai_agents} AI ${features.ai_agents === 1 ? "agent" : "agents"}`,
    );
  }
  if ("channels" in features) {
    const channels = features.channels;
    if (channels === "*") {
      bullets.push(isAr ? "جميع قنوات التواصل" : "All channels");
    } else if (Array.isArray(channels) && channels.length > 0) {
      const names = channels.map((ch) => CHANNEL_LABELS[ch]?.[isAr ? "ar" : "en"] || ch);
      bullets.push(isAr ? `قنوات التواصل: ${names.join("، ")}` : `Channels: ${names.join(", ")}`);
    }
  }
  return bullets;
}

/**
 * Real legal routes (finding 3): localized /{country}/{locale}/terms|privacy
 * exist for every market (public-seo-routes CORE_KEYS + markets legalUrls);
 * an unknown country falls back to the unprefixed /terms + /privacy routes
 * App.jsx also serves. Never a dead link.
 */
export function legalUrls(countryCode, locale = "ar") {
  const slug = String(countryCode || "").trim().toLowerCase();
  if (!getMarket(slug)) return { terms: "/terms", privacy: "/privacy" };
  const lang = locale === "en" ? "en" : "ar";
  return { terms: `/${slug}/${lang}/terms`, privacy: `/${slug}/${lang}/privacy` };
}

export function pricingUrl(countryCode, locale = "ar") {
  const slug = String(countryCode || "").trim().toLowerCase();
  if (!getMarket(slug)) return "/pricing";
  return `/${slug}/${locale === "en" ? "en" : "ar"}/pricing`;
}
