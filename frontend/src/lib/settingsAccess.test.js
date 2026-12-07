import { afterEach, describe, expect, it, vi } from "vitest";
import {
  canSeeSection,
  canWriteSettings,
  loadSettingsAccess,
  resetSettingsAccess,
  visibleNavGroups,
  SETTINGS_READ,
  SETTINGS_WRITE,
} from "@/lib/settingsAccess";
import {
  ACCOUNT_PAGE_ITEMS,
  SETTINGS_NAV_GROUPS,
  SETTINGS_SECTIONS,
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
// The seeded matrix gives the owner every code, billing included.
const OWNER = access("owner", [SETTINGS_READ, SETTINGS_WRITE, "billing:read", "billing:write"]);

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

  it("keeps billing as the only section with a role gate on top of the grant", () => {
    // Section 20 (developers) is gone, so billing is the only section that
    // asks for a role, not only a code. A manager who may read settings still
    // does not see the bill, and a billing manager who may not write settings does.
    const gated = SETTINGS_SECTIONS.filter((section) => section.roles);
    expect(gated.map((section) => section.id)).toEqual(["19"]);
    const billing = sectionBySlug("billing");
    expect(canSeeSection(OWNER, billing)).toBe(true);
    expect(canSeeSection(access("billing_manager", ["billing:read", "billing:write"]), billing)).toBe(true);
    expect(canSeeSection(MANAGER, billing)).toBe(false);
    expect(canSeeSection(access("admin", [SETTINGS_READ, SETTINGS_WRITE]), billing)).toBe(false);
  });

  it("keeps the billing section to the owner and the billing manager", () => {
    // Section 19 asks for a role on top of the grant: a manager who may read settings still
    // does not see the bill, and a billing manager who may not write settings does.
    const billing = sectionBySlug("billing");
    expect(canSeeSection(OWNER, billing)).toBe(true);
    expect(canSeeSection(access("billing_manager", ["billing:read", "billing:write"]), billing)).toBe(true);
    expect(canSeeSection(MANAGER, billing)).toBe(false);
    expect(canSeeSection(access("admin", [SETTINGS_READ, SETTINGS_WRITE]), billing)).toBe(false);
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
  it("puts the personal screens first, because they share a section's slug with deleted pages", () => {
    // The trap: /settings/security is the person's own password screen, while
    // /settings/security/audit-log used to be section 18. A slug-prefix match
    // alone denies a staff member their own screen — and the deleted page
    // must resolve to nothing, not to the personal screen.
    expect(sectionByPath("/settings/security")?.id).toBe("01");
    expect(sectionByPath("/settings/security/audit-log")).toBeNull();
    expect(sectionByPath("/settings/notifications")?.id).toBe("01");
    expect(sectionByPath("/settings/notifications/notification-channels")).toBeNull();
    expect(sectionByPath("/settings")?.id).toBe("01");
  });

  it("resolves a section from its landing and its pages", () => {
    expect(sectionByPath("/settings/store")?.id).toBe("04");
    expect(sectionByPath("/settings/store/brand-identity")?.id).toBe("04");
    expect(sectionByPath("/settings/workspace/data")?.id).toBe("02");
    expect(sectionByPath("/settings/einvoice/connection")?.id).toBe("21");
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
      "/settings/security",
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
