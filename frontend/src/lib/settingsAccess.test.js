import { afterEach, describe, expect, it, vi } from "vitest";
import {
  canSeeSection,
  canWriteSettings,
  loadSettingsAccess,
  resetSettingsAccess,
  sectionIsInApplication,
  visibleNavGroups,
  SETTINGS_READ,
  SETTINGS_WRITE,
} from "@/lib/settingsAccess";
import {
  ACCOUNT_PAGE_ITEMS,
  SETTINGS_NAV_GROUPS,
  sectionByPath,
  sectionBySlug,
} from "@/components/settings/settingsManifest";

/**
 * The grant, not the role name.
 *
 * The seeded matrix (scripts/provision.py ROLE_MATRIX) is the fact these tests stand on:
 * `staff` holds no `settings:*` code at all and `manager` holds `settings:read` but not
 * `settings:write`. Deciding from the role NAME is what offered twenty sections to staff and
 * let a manager type into a field the save refuses.
 */
const access = (roleCode, codes) => ({ roleCode, permissions: new Set(codes) });

const STAFF = access("staff", ["customers:read", "orders:read"]);
const MANAGER = access("manager", [SETTINGS_READ, "settings:branch_write"]);
const OWNER = access("owner", [SETTINGS_READ, SETTINGS_WRITE]);

describe("settings access", () => {
  it("hides every shop section from a member with no settings code", () => {
    for (const slug of ["store", "team", "channels", "ai", "security", "billing", "developers"]) {
      expect(canSeeSection(STAFF, sectionBySlug(slug))).toBe(false);
    }
  });

  it("still shows the person their own account pages", () => {
    // A staff member changes their own password with no settings grant at all.
    expect(canSeeSection(STAFF, sectionBySlug("profile"))).toBe(true);
    for (const item of ACCOUNT_PAGE_ITEMS) {
      expect(canSeeSection(STAFF, item)).toBe(true);
    }
  });

  it("shows the shop to a manager who may read but not write", () => {
    expect(canSeeSection(MANAGER, sectionBySlug("store"))).toBe(true);
    expect(canWriteSettings(MANAGER)).toBe(false);
    expect(canWriteSettings(OWNER)).toBe(true);
  });

  it("keeps the developer section's role gate on top of the grant", () => {
    // Section 20 asks for a role, not only a code: an owner who is a developer sees it, a
    // staff member does not, and the two rules must both hold.
    const developers = sectionBySlug("developers");
    expect(canSeeSection(OWNER, developers)).toBe(true);
    expect(canSeeSection(access("admin", [SETTINGS_READ, SETTINGS_WRITE]), developers)).toBe(true);
    expect(canSeeSection({ roleCode: "staff", permissions: new Set([SETTINGS_READ]) }, developers)).toBe(false);
  });

  it("answers null while the grant is unknown instead of guessing", () => {
    expect(canSeeSection(null, sectionBySlug("store"))).toBeNull();
    expect(canWriteSettings(null)).toBeNull();
  });
});

describe("the answer from /roles/me", () => {
  afterEach(() => {
    resetSettingsAccess();
    vi.unstubAllGlobals();
  });

  const answer = (body) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } })
      )
    );
  };

  it("reads a real answer into the role and its codes", async () => {
    answer({ role_code: "owner", permissions: [SETTINGS_READ, SETTINGS_WRITE] });
    const access = await loadSettingsAccess();
    expect(access.roleCode).toBe("owner");
    expect(canWriteSettings(access)).toBe(true);
  });

  it("refuses to read a payload that is not a role as 'no permissions at all'", async () => {
    // A list, a string or an error body is not a grant of zero codes. Reading it that way put
    // every settings screen behind "you do not have this section" on one bad response.
    for (const body of [[], "denied", { permissions: [SETTINGS_READ] }, null]) {
      resetSettingsAccess();
      answer(body);
      await expect(loadSettingsAccess()).rejects.toThrow();
    }
  });
});

describe("sectionByPath", () => {
  it("puts the personal screens first, because three of them share a section's slug", () => {
    // The trap: /settings/security is the person's own password screen, while
    // /settings/security/audit-log is section 18. A slug-prefix match alone denies a staff
    // member their own screen.
    expect(sectionByPath("/settings/security")?.id).toBe("01");
    expect(sectionByPath("/settings/security/audit-log")?.id).toBe("18");
    expect(sectionByPath("/settings/notifications")?.id).toBe("01");
    expect(sectionByPath("/settings/notifications/notification-channels")?.id).toBe("16");
    expect(sectionByPath("/settings")?.id).toBe("01");
  });

  it("resolves a section from its landing and its pages", () => {
    expect(sectionByPath("/settings/store")?.id).toBe("04");
    expect(sectionByPath("/settings/store/business-profile")?.id).toBe("04");
    expect(sectionByPath("/settings/workspace/data")?.id).toBe("02");
    expect(sectionByPath("/settings/data/import")?.id).toBe("17");
    expect(sectionByPath("/settings/channels/data-sync")?.id).toBe("12");
  });

  it("answers null for an address outside the Center", () => {
    expect(sectionByPath("/dashboard")).toBeNull();
  });
});

describe("the sidebar under a grant", () => {
  const groups = SETTINGS_NAV_GROUPS;

  it("offers a staff member their account and nothing else", () => {
    const visible = visibleNavGroups(groups, (item) => canSeeSection(STAFF, item));
    const routes = visible.flatMap((group) => group.items.map((item) => item.to));
    expect(routes).toEqual([
      "/settings",
      "/settings/login",
      "/settings/security",
      "/settings/preferences",
      "/settings/notifications",
    ]);
    // ...and no empty group headings are left behind.
    expect(visible).toHaveLength(1);
  });

  it("offers a manager every shop section, because read is not write", () => {
    const visible = visibleNavGroups(groups, (item) => canSeeSection(MANAGER, item));
    const routes = visible.flatMap((group) => group.items.map((item) => item.to));
    // Sections link to their LANDING page, so the assertion is a prefix.
    expect(routes.some((to) => to.startsWith("/settings/store"))).toBe(true);
    expect(routes.some((to) => to.startsWith("/settings/team"))).toBe(true);
    expect(routes.some((to) => to.startsWith("/settings/security"))).toBe(true);
  });

  it("shows nothing decided while the grant is still loading", () => {
    const visible = visibleNavGroups(groups, (item) => canSeeSection(null, item));
    expect(visible.flatMap((group) => group.items)).toHaveLength(
      groups.flatMap((group) => group.items).length
    );
  });
});

describe("the sector decides the shop's settings pages", () => {
  const groups = SETTINGS_NAV_GROUPS;

  it("keeps the account's own sections whatever was bought", () => {
    const core = new Set(["catalog", "inventory", "pos", "sales", "returns", "expenses", "reporting"]);
    const routes = visibleNavGroups(groups, () => true, core).flatMap((group) =>
      group.items.map((item) => item.to),
    );
    expect(routes.some((to) => to.startsWith("/settings/team"))).toBe(true);
    expect(routes.some((to) => to.startsWith("/settings/security"))).toBe(true);
    expect(routes.some((to) => to.startsWith("/settings/billing"))).toBe(true);
  });

  it("hides a module's section when the module is not in the shell", () => {
    const core = new Set(["catalog", "inventory", "pos", "sales", "returns", "expenses", "reporting"]);
    const routes = visibleNavGroups(groups, () => true, core).flatMap((group) =>
      group.items.map((item) => item.to),
    );
    expect(routes.some((to) => to.startsWith("/settings/purchasing"))).toBe(false);
    expect(routes.some((to) => to.startsWith("/settings/catalog"))).toBe(true);
  });

  it("shows the section again once the module is bought", () => {
    const withPurchasing = new Set(["catalog", "purchasing"]);
    const routes = visibleNavGroups(groups, () => true, withPurchasing).flatMap((group) =>
      group.items.map((item) => item.to),
    );
    expect(routes.some((to) => to.startsWith("/settings/purchasing"))).toBe(true);
  });

  it("filters nothing while the shell is unknown", () => {
    const all = groups.flatMap((group) => group.items).length;
    const visible = visibleNavGroups(groups, () => true, null);
    expect(visible.flatMap((group) => group.items)).toHaveLength(all);
  });

  it("never names a module the application does not have", () => {
    const known = new Set([
      "catalog",
      "inventory",
      "purchasing",
      "pos",
      "sales",
      "returns",
      "customers",
      "expenses",
      "reporting",
      "integrations",
      "ai",
    ]);
    for (const group of groups) {
      for (const item of group.items) {
        if (!item.module) continue;
        expect(known.has(item.module)).toBe(true);
      }
    }
  });

  it("treats a section with no module as the account's", () => {
    expect(sectionIsInApplication({ slug: "team" }, new Set(["catalog"]))).toBe(true);
    expect(sectionIsInApplication({ slug: "purchasing", module: "purchasing" }, new Set(["catalog"]))).toBe(
      false,
    );
  });

  it("never offers a platform section inside a sector application", () => {
    // The automation engine, the data-retention policy, the security governance and the
    // developer keys configure the platform that hosts the shop, not the shop's trade.
    for (const slug of ["automation", "data", "security", "developers"]) {
      const section = sectionBySlug(slug);
      expect(section?.surface).toBe("platform");
      expect(sectionIsInApplication(section, new Set(["catalog", "sales"]))).toBe(false);
    }
    // The shop's own sections and the bill it pays are untouched.
    for (const slug of ["store", "locations", "team", "billing"]) {
      expect(sectionBySlug(slug)?.surface).toBeUndefined();
      expect(sectionIsInApplication(sectionBySlug(slug), new Set(["catalog"]))).toBe(true);
    }
  });

  it("keeps every platform section out of the shop's navigation, and the rest in", () => {
    const canSee = () => true;
    const groups = visibleNavGroups(SETTINGS_NAV_GROUPS, canSee, new Set(["catalog"]));
    const shown = groups.flatMap((g) => g.items.map((i) => i.slug));
    for (const slug of ["automation", "data", "security", "developers"]) {
      expect(shown).not.toContain(slug);
    }
    for (const slug of ["workspace", "team", "store", "locations", "billing"]) {
      expect(shown).toContain(slug);
    }
  });

  it("filters nothing when the shell has not answered", () => {
    const groups = visibleNavGroups(SETTINGS_NAV_GROUPS, () => true, null);
    const shown = groups.flatMap((g) => g.items.map((i) => i.slug));
    expect(shown).toContain("developers");
  });
});
