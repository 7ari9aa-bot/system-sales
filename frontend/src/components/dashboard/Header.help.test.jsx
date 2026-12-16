import { describe, expect, it, vi } from "vitest";
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: vi.fn(() => Promise.resolve([])), apiCached: vi.fn(() => Promise.resolve([])) }));
vi.mock("@/hooks/useUsageSummary", () => ({ default: () => null }));
import { HELP_ITEMS } from "./Header";

// Review team 2: Documentation / Keyboard shortcuts / Settings all navigated
// to /settings (duplicate React keys too) and Contact support went to
// /settings/security. Help must go where its label says, or not exist.
describe("Header help menu destinations", () => {
  it("every item has a unique id and an honest destination", () => {
    expect(new Set(HELP_ITEMS.map((h) => h.id)).size).toBe(HELP_ITEMS.length);
    const byId = Object.fromEntries(HELP_ITEMS.map((h) => [h.id, h.to ?? h.href]));
    expect(byId.docs).toBe("/support");
    expect(byId.support).toBe("/support#contact");
    expect(byId.settings).toBe("/settings");
    expect(byId.shortcuts).toBeUndefined();
  });
});
