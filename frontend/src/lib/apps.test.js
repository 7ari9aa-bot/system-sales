// Failing-first tests for the apps layer (Phase 3, frontend worker).
// The app IS the workspace's vertical (design §1): one vertical per
// workspace, carried as business.vertical. The frontend resolves the
// active app from the session context (user.apps, backend contract §10.3)
// with a tenants fallback, never from tenants[0].
import { describe, expect, it, vi, beforeEach } from "vitest";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(),
  publicApi: vi.fn(),
}));

const store = () => {
  const m = new Map();
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: (k) => m.delete(k),
    clear: () => m.clear(),
  };
};
vi.stubGlobal("localStorage", store());
vi.stubGlobal("window", { localStorage });

const lib = await import("./apps");
const { api, publicApi } = await import("@/lib/api");

const tenant = (over = {}) => ({
  id: "t-apparel",
  name: "براند كوتون",
  slug: "brand-kwtwn",
  role_code: "owner",
  currency: "EGP",
  sector: "apparel",
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
});

describe("normaliseVerticalId", () => {
  it.each([
    ["clothes", "apparel"],
    ["fashion", "apparel"],
    ["restaurants", "restaurant"],
    ["pharmacies", "pharmacy"],
    ["apparel", "apparel"],
    ["retail", "retail"],
    ["shoes", "shoes"],
    ["restaurant", "restaurant"],
    ["pharmacy", "pharmacy"],
    ["general", "general"],
    ["  APPAREL ", "apparel"],
  ])("maps %s to %s", (raw, expected) => {
    expect(lib.normaliseVerticalId(raw)).toBe(expected);
  });
  it("falls back to general for empty input", () => {
    expect(lib.normaliseVerticalId("")).toBe("general");
    expect(lib.normaliseVerticalId(null)).toBe("general");
    expect(lib.normaliseVerticalId(undefined)).toBe("general");
  });
});

describe("FALLBACK_VERTICALS (signup cards without the server)", () => {
  it("lists apparel and retail as live, shoes/restaurant/pharmacy as coming soon", () => {
    const byId = Object.fromEntries(lib.FALLBACK_VERTICALS.map((v) => [v.id, v]));
    expect(lib.isVerticalAvailable(byId.apparel)).toBe(true);
    expect(lib.isVerticalAvailable(byId.retail)).toBe(true);
    expect(lib.isVerticalAvailable(byId.shoes)).toBe(false);
    expect(lib.isVerticalAvailable(byId.restaurant)).toBe(false);
    expect(lib.isVerticalAvailable(byId.pharmacy)).toBe(false);
    expect(byId.shoes.coming_soon).toBe(true);
    expect(byId.restaurant.coming_soon).toBe(true);
    expect(byId.pharmacy.coming_soon).toBe(true);
  });
  it("gives every card the exact shape GET /api/v1/apps/verticals returns", () => {
    for (const v of lib.FALLBACK_VERTICALS) {
      expect(Object.keys(v).sort()).toEqual(
        ["available", "colour_primary", "coming_soon", "description_ar", "description_en", "icon", "id", "name_ar", "name_en", "tagline_ar", "tagline_en"].sort(),
      );
      expect(v.name_ar).toBeTruthy();
      expect(v.tagline_ar).toBeTruthy();
      expect(v.description_ar).toBeTruthy();
    }
  });
  it("selects nothing by itself — no card is pre-selected", () => {
    expect(lib.FALLBACK_VERTICALS.some((v) => v.selected)).toBe(false);
  });
});

describe("fetchVerticals", () => {
  it("returns the server list through the exact contract shape", async () => {
    const server = [
      { id: "apparel", name_ar: "ملابس", tagline_ar: "بيع ملابس بمقاسات وألوان", icon: "shirt", colour_primary: "#7c5cbf", available: true, coming_soon: false },
      { id: "shoes", name_ar: "أحذية", tagline_ar: "بيع أحذية بمقاسات", icon: "footprints", colour_primary: "#b45309", available: false, coming_soon: true },
    ];
    publicApi.mockResolvedValue(server);
    await expect(lib.fetchVerticals()).resolves.toEqual(server);
    // GET explicitly: publicApi defaults to POST and the route is GET-only,
    // so a bare call 405s and register silently shows the fallback cards.
    expect(publicApi).toHaveBeenCalledWith("/apps/verticals", { method: "GET" });
  });
  it("falls back to the built-in cards when the endpoint is missing or empty", async () => {
    publicApi.mockRejectedValueOnce(new Error("404"));
    await expect(lib.fetchVerticals()).resolves.toEqual(lib.FALLBACK_VERTICALS);
    publicApi.mockResolvedValueOnce([]);
    await expect(lib.fetchVerticals()).resolves.toEqual(lib.FALLBACK_VERTICALS);
    publicApi.mockResolvedValueOnce({ nope: true });
    await expect(lib.fetchVerticals()).resolves.toEqual(lib.FALLBACK_VERTICALS);
  });
});

describe("userApps", () => {
  it("reads the session's apps list when the backend carries it", () => {
    const user = {
      tenants: [tenant()],
      apps: [
        { id: "w1", tenant_id: "t1", workspace_id: "w1", name: "متجر الملابس", vertical: "apparel", role_code: "owner", last_used_at: "2026-12-07T10:00:00Z" },
        { id: "w2", tenant_id: "t2", workspace_id: "w2", name: "المطعم", sector: "restaurant", last_used_at: "2026-12-06T10:00:00Z" },
      ],
    };
    const apps = lib.userApps(user);
    expect(apps).toHaveLength(2);
    expect(apps[0]).toMatchObject({ id: "w1", tenant_id: "t1", workspace_id: "w1", vertical: "apparel" });
    // a sector spelling on an app entry normalises to the vertical vocabulary
    expect(apps[1].vertical).toBe("restaurant");
  });
  it("falls back to one app per tenant when the session carries no apps list", () => {
    const apps = lib.userApps({ tenants: [tenant(), tenant({ id: "t2", name: "مطعم", sector: "restaurants" })] });
    expect(apps).toHaveLength(2);
    expect(apps[0]).toMatchObject({ id: "t-apparel", tenant_id: "t-apparel", vertical: "apparel" });
    expect(apps[1].vertical).toBe("restaurant");
  });
  it("answers [] for an account with no membership", () => {
    expect(lib.userApps({ tenants: [] })).toEqual([]);
    expect(lib.userApps(null)).toEqual([]);
  });
});

describe("activeApp — the app the user is in, never tenants[0]", () => {
  const twoApps = {
    tenants: [tenant(), tenant({ id: "t2", name: "مطعم", sector: "restaurants" })],
    apps: [
      { id: "w1", tenant_id: "t-apparel", workspace_id: "w1", name: "براند كوتون", vertical: "apparel", last_used_at: "2026-12-06T10:00:00Z" },
      { id: "w2", tenant_id: "t2", workspace_id: "w2", name: "مطعم", vertical: "restaurant", last_used_at: "2026-12-07T10:00:00Z" },
    ],
  };
  it("honours the remembered app first", () => {
    lib.rememberLastApp("w1");
    expect(lib.activeApp(twoApps).id).toBe("w1");
  });
  it("falls back to the most recently used app", () => {
    expect(lib.activeApp(twoApps).id).toBe("w2");
  });
  it("a remembered id that matches nothing falls through instead of guessing wrong", () => {
    lib.rememberLastApp("w-gone");
    expect(lib.activeApp(twoApps).id).toBe("w2");
  });
  it("a single app is active without any remembering", () => {
    expect(lib.activeApp({ tenants: [tenant()] }).id).toBe("t-apparel");
  });
  it("answers null when there is no app at all", () => {
    expect(lib.activeApp({ tenants: [] })).toBeNull();
    expect(lib.activeApp(null)).toBeNull();
  });
});

describe("needsAppChoice + postLoginDestination — sign-in never asks, except on a new device", () => {
  const twoApps = {
    tenants: [tenant(), tenant({ id: "t2", sector: "restaurants" })],
    apps: [
      { id: "w1", tenant_id: "t-apparel", workspace_id: "w1", vertical: "apparel", last_used_at: "2026-12-07T10:00:00Z" },
      { id: "w2", tenant_id: "t2", workspace_id: "w2", vertical: "restaurant", last_used_at: null },
    ],
  };
  it("a last app means straight to the destination — no question, no cards", () => {
    expect(lib.needsAppChoice(twoApps)).toBe(false);
    expect(lib.postLoginDestination(twoApps, "/dashboard")).toBe("/dashboard");
    expect(lib.postLoginDestination(twoApps, "/inbox")).toBe("/inbox");
  });
  it("no last app on a new device means the one-click choice screen, keeping returnTo", () => {
    const fresh = { tenants: twoApps.tenants, apps: twoApps.apps.map((a) => ({ ...a, last_used_at: null })) };
    expect(lib.needsAppChoice(fresh)).toBe(true);
    expect(lib.postLoginDestination(fresh, "/inbox")).toBe("/choose-app?returnTo=%2Finbox");
    expect(lib.postLoginDestination(fresh, "/dashboard")).toBe("/choose-app?returnTo=%2Fdashboard");
  });
  it("one app never needs a choice", () => {
    expect(lib.needsAppChoice({ tenants: [tenant()] })).toBe(false);
  });
  it("no apps never needs a choice (that is the not-registered path, not a picker)", () => {
    expect(lib.needsAppChoice({ tenants: [] })).toBe(false);
  });
});

describe("resolveActiveSector — the dashboard resolver reads the app entity", () => {
  it("reads the active app's vertical, not tenants[0].sector", () => {
    const user = {
      tenants: [tenant({ sector: "apparel" }), tenant({ id: "t2", sector: "restaurants" })],
      apps: [
        { id: "w1", tenant_id: "t-apparel", workspace_id: "w1", vertical: "apparel", last_used_at: null },
        { id: "w2", tenant_id: "t2", workspace_id: "w2", vertical: "restaurant", last_used_at: "2026-12-07T10:00:00Z" },
      ],
    };
    const resolved = lib.resolveActiveSector(user, null);
    expect(resolved.sector).toBe("restaurant");
    expect(resolved.isRestaurants).toBe(true);
    expect(resolved.isApparel).toBe(false);
  });
  it("falls back to the single tenant's sector, then general — never a stored sector", () => {
    expect(lib.resolveActiveSector({ tenants: [tenant({ sector: "retail" })] }, null).sector).toBe("retail");
    // Deep-audit A38: a previous account's stored sector must not leak into
    // this account's dashboard.
    expect(lib.resolveActiveSector({ tenants: [] }, "apparel").sector).toBe("general");
    expect(lib.resolveActiveSector({ tenants: [] }, null).sector).toBe("general");
    expect(lib.resolveActiveSector(null, null).sector).toBe("general");
  });
  it("normalises the legacy spellings instead of defaulting unknown values to apparel", () => {
    expect(lib.resolveActiveSector({ tenants: [tenant({ sector: "clothes" })] }, null).sector).toBe("apparel");
    expect(lib.resolveActiveSector({ tenants: [tenant({ sector: "shoes" })] }, null).sector).toBe("shoes");
    expect(lib.resolveActiveSector({ tenants: [tenant({ sector: "mystery" })] }, null).sector).toBe("mystery");
  });
});

describe("createApp — + new app runs signup steps 2–3 only", () => {
  it("posts vertical + shop data to the apps endpoint", async () => {
    api.mockResolvedValue({ id: "w9", tenant_id: "t9" });
    await lib.createApp({ vertical: "restaurant", shopName: "مطعم النيل", country: "EG", city: "القاهرة", phone: "01012345678", branches: "1", plan: "starter" });
    expect(api).toHaveBeenCalledWith("/apps", {
      method: "POST",
      body: expect.objectContaining({
        vertical: "restaurant",
        sector: "restaurant",
        shop_name: "مطعم النيل",
        country_code: "EG",
        city: "القاهرة",
        phone: "01012345678",
        branches: "1",
        plan_code: "starter",
      }),
    });
  });
  it("sends per-vertical extras only when the step collected them", async () => {
    api.mockResolvedValue({});
    await lib.createApp({ vertical: "restaurant", shopName: "م", country: "EG", tables: "12", serviceModel: "dine-in" });
    expect(api.mock.calls[0][1].body).toMatchObject({ tables: "12", service_model: "dine-in" });
    expect(api.mock.calls[0][1].body).not.toHaveProperty("licence_number");
  });
});

describe("rememberLastApp storage", () => {
  it("round-trips and forgets", () => {
    lib.rememberLastApp("w1");
    expect(lib.readLastAppId()).toBe("w1");
    lib.forgetLastApp();
    expect(lib.readLastAppId()).toBeNull();
  });
  it("ignores a blank id", () => {
    lib.rememberLastApp("  ");
    expect(lib.readLastAppId()).toBeNull();
  });
});
