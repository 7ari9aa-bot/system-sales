// UX-pass Part 1, findings 3+4: the signup plan step showed English-only
// plan names with no price/limits/trial, and dead terms/privacy text.
// Prices/limits/descriptions must come from the SAME catalogue the
// marketing pricing page renders (GET /public/markets/{country}) — no
// second hardcoded copy in the wizard.
import { readFileSync } from "node:fs";
import { describe, expect, it, vi, beforeEach } from "vitest";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), publicApi: vi.fn() }));
const lib = await import("./planCatalogue");
const { publicApi } = await import("@/lib/api");
beforeEach(() => vi.clearAllMocks());

const EG_PLANS = [
  { code: "starter", name: "Starter", custom_price: false, description_ar: "للمتاجر الناشئة", description_en: "For new stores", features: { max_users: 3, channels: ["whatsapp", "webchat"], ai_agents: 1 }, prices: [{ interval: "month", price: 0, currency: "EGP" }] },
  { code: "basic", name: "Basic", custom_price: false, description_ar: "للمتاجر الصغيرة", description_en: "For small stores", features: { max_users: 5, channels: ["whatsapp", "telegram", "webchat"], ai_agents: 1 }, prices: [{ interval: "month", price: 590, currency: "EGP" }, { interval: "year", price: 6018, currency: "EGP" }] },
  { code: "enterprise", name: "Enterprise", custom_price: true, description_ar: "للعمليات الكبيرة", description_en: "For large operations", features: { max_users: null, channels: "*", ai_agents: null, custom: true }, prices: [{ interval: "month", price: 0, currency: "EGP" }] },
];

describe("plan catalogue source", () => {
  it("fetches the public markets catalogue for the shop country", async () => {
    publicApi.mockResolvedValue({ plans: EG_PLANS });
    await expect(lib.fetchPlanCatalogue("EG")).resolves.toEqual(EG_PLANS);
    expect(publicApi).toHaveBeenCalledWith("/public/markets/eg", { method: "GET" });
  });
  it("rejects a catalogue with no plans instead of inventing prices", async () => {
    publicApi.mockResolvedValue({ plans: [] });
    await expect(lib.fetchPlanCatalogue("SA")).rejects.toThrow();
  });
  it("has no hardcoded plan prices in the module", () => {
    const src = readFileSync(new URL("./planCatalogue.js", import.meta.url), "utf8");
    expect(src).not.toMatch(/\b590\b|\b1500\b|\b3500\b/);
  });
});

describe("plan display", () => {
  it("names plans in Arabic first (English kept as the catalogue name)", () => {
    expect(lib.planDisplayName("basic", "ar")).toBe("الأساسية");
    expect(lib.planDisplayName("enterprise", "ar")).toBe("الشركات الكبيرة");
    expect(lib.planDisplayName("basic", "en")).toBe("Basic");
  });
  it("formats the monthly price with the marketing formatter", () => {
    const label = lib.planPriceLabel(EG_PLANS[1], { locale: "ar", country: "EG" });
    expect(label).toContain("ج.م");
    expect(label).toMatch(/شهرياً/);
    expect(label.startsWith("\u2067")).toBe(true);
    expect(label.endsWith("\u2069")).toBe(true);
    expect(label).not.toMatch(/6018|٦٬٠١٨/); // monthly, not the yearly total
  });
  it("free plan says free; custom plan says contact sales, never 0", () => {
    expect(lib.planPriceLabel(EG_PLANS[0], { locale: "ar", country: "EG" })).toMatch(/مجاناً/);
    const ent = lib.planPriceLabel(EG_PLANS[2], { locale: "ar", country: "EG" });
    expect(ent).toMatch(/المبيعات/);
    expect(ent).not.toMatch(/0|٠/);
  });
  it("renders key limits in plain Arabic from API features", () => {
    const bullets = lib.planLimitBullets(EG_PLANS[1].features, "ar");
    expect(bullets.join(" ")).toMatch(/5 مستخدمين|٥ مستخدمين/);
    expect(bullets.join(" ")).toMatch(/واتساب/);
    expect(lib.planLimitBullets(EG_PLANS[2].features, "ar").join(" ")).toMatch(/بلا حد/);
    expect(lib.planLimitBullets({ unknown_key: 9 }, "ar")).toEqual([]);
  });
  it("trial length matches the backend start_trial default", () => {
    const backend = readFileSync(new URL("../../../backend/app/modules/billing/services/subscriptions.py", import.meta.url), "utf8");
    const m = backend.match(/async def start_trial\([\s\S]*?days: int = (\d+)/);
    expect(m).not.toBeNull();
    expect(lib.TRIAL_DAYS).toBe(Number(m[1]));
  });
});

describe("legal links (finding 3)", () => {
  it("points at the real localized terms/privacy routes for the shop country", () => {
    expect(lib.legalUrls("EG", "ar")).toEqual({ terms: "/eg/ar/terms", privacy: "/eg/ar/privacy" });
    expect(lib.legalUrls("SA", "en")).toEqual({ terms: "/sa/en/terms", privacy: "/sa/en/privacy" });
  });
  it("falls back to the unprefixed legal routes for an unknown country", () => {
    expect(lib.legalUrls("XX", "ar")).toEqual({ terms: "/terms", privacy: "/privacy" });
  });
});
