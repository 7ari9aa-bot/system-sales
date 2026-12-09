import { api, publicApi } from "@/lib/api";

/**
 * The apps layer (Phase 3, sign-in/apps round; design §1, §10).
 *
 * The app IS the workspace's vertical: one vertical per workspace, carried
 * as the `business.vertical` registry key on the workspace object. The
 * frontend never invents the app from `tenants[0]` — it reads the session
 * context the backend carries (`user.apps` + the last-used app, contract
 * §10.3) and falls back to one app per tenant membership only when the
 * session carries no apps list yet.
 *
 * ENDPOINT CONTRACT (packs worker owns /apps/verticals, backend worker owns
 * /apps — both documented in design §10; this file is the ONE place that
 * names the paths, so a shape change lands here):
 *   GET  /api/v1/apps/verticals  → [{id, name_ar, tagline_ar, description_ar, icon,
 *                                     colour_primary, available, coming_soon}]
 *   POST /api/v1/apps            {vertical, sector, shop_name, country_code,
 *                                 city?, phone?, branches?, tables?,
 *                                 service_model?, licence_number?, plan_code?}
 * The verticals list is public (the signup page reads it signed-out), so it
 * goes through publicApi; a missing/empty answer falls back to the built-in
 * cards below so signup never breaks on a not-yet-deployed endpoint.
 */

export const APPS_API = Object.freeze({
  verticals: "/apps/verticals",
  create: "/apps",
});

/** localStorage: the last app this browser entered (per-account validated —
 *  a stored id only counts when it matches one of the account's own apps). */
export const LAST_APP_KEY = "fihrist:last-app-id";
/** localStorage: the sector saved at registration (legacy fallback only). */
export const ACTIVE_SECTOR_KEY = "fihrist_active_sector";

/** The canonical vertical vocabulary. Legacy spellings map onto it; an
 * unknown value is kept as-is (never silently relabelled apparel — that
 * default is what sent every unknown sector to the apparel dashboard). */
const VERTICAL_ALIASES = Object.freeze({
  clothes: "apparel",
  fashion: "apparel",
  restaurants: "restaurant",
  pharmacies: "pharmacy",
});

export function normaliseVerticalId(raw) {
  const value = typeof raw === "string" ? raw.trim().toLowerCase() : "";
  if (!value) return "general";
  return VERTICAL_ALIASES[value] || value;
}

/** Built-in choice cards, used when GET /apps/verticals is unavailable.
 *  Shoes ships as "coming soon" (design §10.8): its model is inference
 *  until a real shoe-shop owner verifies it — no wrong model is built.
 *  Restaurant/pharmacy are coming-soon until they pass the §5 launch
 *  checklist. The shape is exactly the endpoint's shape. */
export const FALLBACK_VERTICALS = Object.freeze([
  { id: "apparel", name_ar: "ملابس", name_en: "Apparel", tagline_ar: "بيع ملابس بمقاسات وألوان", tagline_en: "Sell clothing by size and colour", description_ar: "اختره إذا كنت تبيع ملابس وتحتاج إلى مقاسات وألوان لكل قطعة.", description_en: "Choose this if you sell clothing and need sizes and colours for every piece.", icon: "shirt", colour_primary: "#7c5cbf", available: true, coming_soon: false },
  { id: "retail", name_ar: "تجارة عامة", name_en: "Retail", tagline_ar: "بيع منتجات متنوعة بدون مقاسات", tagline_en: "Sell varied products without sizes", description_ar: "اختره إذا كنت تبيع منتجات متنوعة لا تحتاج إلى مقاسات وألوان.", description_en: "Choose this if you sell varied products that need no sizes or colours.", icon: "shopping-bag", colour_primary: "#0e7490", available: true, coming_soon: false },
  { id: "shoes", name_ar: "أحذية", name_en: "Shoes", tagline_ar: "بيع أحذية بمقاسات أوروبية وأمريكية", tagline_en: "Sell shoes in EU, US and UK sizes", description_ar: "اختره إذا كنت تبيع أحذية وتحتاج إلى مقاساتها المختلفة.", description_en: "Choose this if you sell shoes and need their size systems.", icon: "footprints", colour_primary: "#b45309", available: false, coming_soon: true },
  { id: "restaurant", name_ar: "مطعم", name_en: "Restaurant", tagline_ar: "قوائم وطاولات ومطبخ", tagline_en: "Menus, tables and kitchen", description_ar: "اختره إذا كنت تدير مطعمًا بقوائم طعام وطاولات ومطبخ.", description_en: "Choose this if you run a restaurant with menus, tables and a kitchen.", icon: "utensils", colour_primary: "#c2410c", available: false, coming_soon: true },
  { id: "pharmacy", name_ar: "صيدلية", name_en: "Pharmacy", tagline_ar: "أدوية بدفعات وتواريخ انتهاء", tagline_en: "Drugs with batches and expiry dates", description_ar: "اختره إذا كنت تدير صيدلية وتحتاج إلى دفعات وتواريخ انتهاء.", description_en: "Choose this if you run a pharmacy and need batches and expiry dates.", icon: "pill", colour_primary: "#15803d", available: false, coming_soon: true },
]);

export function isVerticalAvailable(vertical) {
  return Boolean(vertical) && vertical.available !== false && !vertical.coming_soon;
}

function isVerticalList(value) {
  return Array.isArray(value) && value.length > 0 && value.every((v) => v && typeof v.id === "string");
}

/** The choice cards for signup step 2 / + new app. Never throws: a signup
 *  page must not die because the verticals endpoint is not deployed yet. */
export async function fetchVerticals() {
  return (await fetchVerticalsResult()).verticals;
}

/** Same fetch, but the caller learns whether the cards came from the server
 *  or the built-in fallback — the fallback's availability can diverge from
 *  the server's, so the wizard must say so and offer a retry instead of
 *  silently presenting it as live data (deep-audit A09). */
export async function fetchVerticalsResult() {
  try {
    // publicApi defaults to POST (its auth callers); the verticals list is a
    // GET-only route, so omitting the method answered 405 on every register
    // page load and the wizard always fell back to the built-in cards.
    const data = await publicApi(APPS_API.verticals, { method: "GET" });
    if (isVerticalList(data)) return { verticals: data, source: "server" };
  } catch {
    /* fall through to the built-in cards, labelled as such */
  }
  return { verticals: FALLBACK_VERTICALS, source: "fallback" };
}

/** The vertical's display name/description in the page language. */
export function verticalName(vertical, locale) {
  if (!vertical) return "";
  return locale === "en" ? vertical.name_en || vertical.name_ar : vertical.name_ar;
}
export function verticalDescription(vertical, locale) {
  if (!vertical) return "";
  return locale === "en"
    ? vertical.description_en || vertical.description_ar || vertical.tagline_ar
    : vertical.description_ar || vertical.tagline_ar;
}

function readStorage(key) {
  try {
    return window.localStorage.getItem(key) || null;
  } catch {
    return null;
  }
}

function writeStorage(key, value) {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
  } catch {
    /* private mode: the app is remembered server-side instead */
  }
}

export function readLastAppId() {
  return readStorage(LAST_APP_KEY);
}

export function rememberLastApp(appId) {
  const id = typeof appId === "string" ? appId.trim() : "";
  writeStorage(LAST_APP_KEY, id || null);
}

export function forgetLastApp() {
  writeStorage(LAST_APP_KEY, null);
}

function normaliseApp(entry, fallbackId) {
  const id = entry?.id ?? entry?.app_id ?? entry?.workspace_id ?? entry?.tenant_id ?? fallbackId;
  const resolvedId = id != null ? String(id) : null;
  return {
    id: resolvedId,
    // A tenant row carries its id, not tenant_id: the app id IS the tenant id there.
    tenant_id: entry?.tenant_id != null ? String(entry.tenant_id) : resolvedId,
    workspace_id: entry?.workspace_id != null ? String(entry.workspace_id) : null,
    name: entry?.name || entry?.shop_name || entry?.display_name || "",
    vertical: normaliseVerticalId(entry?.vertical ?? entry?.sector),
    role_code: entry?.role_code || entry?.role || null,
    last_used_at: entry?.last_used_at ?? entry?.lastUsedAt ?? null,
  };
}

/** The account's apps, in a single shape, from either source. */
export function userApps(user) {
  if (Array.isArray(user?.apps) && user.apps.length > 0) {
    return user.apps.map((entry) => normaliseApp(entry)).filter((app) => app.id);
  }
  if (Array.isArray(user?.tenants)) {
    return user.tenants
      .map((tenant) => normaliseApp({ ...tenant, id: tenant.id }))
      .filter((app) => app.id);
  }
  return [];
}

/** The app the user is in: the remembered app when it is still theirs,
 *  else the most recently used app, else the single app they own. Never
 *  tenants[0] by position — position is not a choice. */
export function activeApp(user) {
  const apps = userApps(user);
  if (apps.length === 0) return null;
  const remembered = readLastAppId();
  if (remembered) {
    const match = apps.find((app) => app.id === remembered);
    if (match) return match;
  }
  const used = apps
    .filter((app) => app.last_used_at)
    .sort((a, b) => String(b.last_used_at).localeCompare(String(a.last_used_at)));
  if (used.length > 0) return used[0];
  if (apps.length === 1) return apps[0];
  return null;
}

/** True only when the sign-in must show the one-click choice screen: more
 *  than one app and no last app anywhere (server last-used, remembered id,
 *  or a single app). A new device with several apps is the only case. */
export function needsAppChoice(user) {
  const apps = userApps(user);
  return apps.length > 1 && !activeApp(user);
}

/** Where a fresh sign-in lands. Straight to the last app — no question, no
 *  cards, no intermediate screen. The choice screen gets the returnTo so
 *  the deep link survives the picker. */
export function postLoginDestination(user, returnTo) {
  const destination = returnTo || "/dashboard";
  if (!needsAppChoice(user)) return destination;
  return `/choose-app?returnTo=${encodeURIComponent(destination)}`;
}

/** The dashboard resolver, pure so it is testable without a React tree:
 *  the active app's vertical first, then the single tenant's sector, then
 *  the stored registration sector, then "general". Unknown values stay
 *  unknown — the dashboard's generic fallback handles them; they are never
 *  relabelled apparel. */
export function resolveActiveSector(user, storedSector) {
  const app = activeApp(user);
  // No stored-sector fallback (deep-audit A38): localStorage survives logout,
  // so a second account on the same browser inherited the first account's
  // vertical. The sector comes from the account's own apps/tenant or it is
  // "general" — and while the user is still loading the dashboard shows a
  // skeleton instead of guessing apparel (pages/Home.jsx).
  void storedSector;
  const raw =
    app?.vertical ||
    (Array.isArray(user?.tenants) && user.tenants.length === 1 ? user.tenants[0]?.sector : null) ||
    "general";
  const sector = normaliseVerticalId(raw);
  return {
    sector,
    app,
    isApparel: sector === "apparel",
    isRestaurants: sector === "restaurants" || sector === "restaurant",
    isPharmacies: sector === "pharmacies" || sector === "pharmacy",
  };
}

/** + new app (signup steps 2–3 only): vertical + shop data for the SAME
 *  account, starting from the clean vertical pack — nothing is copied from
 *  the first app. `sector` is sent alongside `vertical`: registration
 *  speaks `sector` today, the pack system speaks `vertical`; the server
 *  reads whichever it owns and ignores the other. */
export async function createApp({ vertical, shopName, country, city, phone, branches, tables, serviceModel, licenceNumber, plan }) {
  const body = {};
  const id = normaliseVerticalId(vertical);
  body.vertical = id;
  body.sector = id;
  const name = typeof shopName === "string" ? shopName.trim() : "";
  if (name) body.shop_name = name;
  if (typeof country === "string" && country.trim()) body.country_code = country.trim();
  if (typeof city === "string" && city.trim()) body.city = city.trim();
  if (typeof phone === "string" && phone.trim()) body.phone = phone.trim();
  if (typeof branches === "string" && branches.trim()) body.branches = branches.trim();
  if (typeof tables === "string" && tables.trim()) body.tables = tables.trim();
  if (typeof serviceModel === "string" && serviceModel.trim()) body.service_model = serviceModel.trim();
  if (typeof licenceNumber === "string" && licenceNumber.trim()) body.licence_number = licenceNumber.trim();
  if (typeof plan === "string" && /^[a-z0-9-]{1,31}$/.test(plan.trim())) body.plan_code = plan.trim();
  return api(APPS_API.create, { method: "POST", body });
}
