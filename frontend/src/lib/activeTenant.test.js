import { describe, expect, it, vi, beforeEach } from "vitest";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), getTokens: () => ({ session: true }), api: vi.fn(), publicApi: vi.fn() }));

const store = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), clear: () => m.clear() };
};
vi.stubGlobal("localStorage", store());
vi.stubGlobal("window", { localStorage });

const { activeTenant, activeTenantId } = await import("./activeTenant");
const { rememberLastApp } = await import("./apps");

const membership = { id: "t1", name: "Shop", slug: "shop", role_code: "owner" };

beforeEach(() => {
  window.localStorage.clear();
});

describe("activeTenantId", () => {
  it("answers with the account's single membership", () => {
    expect(activeTenantId({ tenants: [membership] })).toBe("t1");
  });

  it("refuses to guess when the account belongs to more than one workspace", () => {
    expect(activeTenantId({ tenants: [membership, { ...membership, id: "t2" }] })).toBeNull();
  });

  it("answers null for a signed-in account with no workspace", () => {
    expect(activeTenantId({ tenants: [] })).toBeNull();
    expect(activeTenantId(null)).toBeNull();
  });
});

describe("activeTenant", () => {
  it("returns the membership row, not just its id", () => {
    expect(activeTenant({ tenants: [membership] })).toEqual(membership);
  });

  it("returns null when the workspace cannot be resolved", () => {
    expect(activeTenant({ tenants: [] })).toBeNull();
  });
});

// Sign-in/apps layer: a multi-tenant account is no longer read-degraded.
// When an app is active (the profile-card switcher / the last-used app), the
// settings screens resolve THAT tenant and their writes stay enabled.
describe("activeTenant with a chosen app", () => {
  const two = {
    tenants: [
      membership,
      { ...membership, id: "t2", name: "Second shop", slug: "second" },
    ],
    apps: [
      { id: "w1", tenant_id: "t1", workspace_id: "w1", name: "Shop", vertical: "apparel", last_used_at: "2026-12-06T10:00:00Z" },
      { id: "w2", tenant_id: "t2", workspace_id: "w2", name: "Second shop", vertical: "restaurant", last_used_at: "2026-12-07T10:00:00Z" },
    ],
  };

  it("answers with the active app's tenant instead of null", () => {
    expect(activeTenantId(two)).toBe("t2");
    expect(activeTenant(two)).toEqual({ ...membership, id: "t2", name: "Second shop", slug: "second" });
  });

  it("honours the remembered app over the last-used one", () => {
    rememberLastApp("w1");
    expect(activeTenantId(two)).toBe("t1");
    expect(activeTenant(two)).toEqual(membership);
  });

  it("still refuses to guess when no app is active at all", () => {
    const noLast = { tenants: two.tenants, apps: two.apps.map((a) => ({ ...a, last_used_at: null })) };
    expect(activeTenantId(noLast)).toBeNull();
    expect(activeTenant(noLast)).toBeNull();
  });
});
