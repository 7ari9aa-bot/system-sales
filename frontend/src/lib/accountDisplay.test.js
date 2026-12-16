/**
 * The profile shows the BRAND name, not the email (HAMED, 2026-12-07):
 * the account pill, the settings pill and the dashboard greeting all take
 * their primary label from the active store/brand name. The email only ever
 * appears as a secondary line inside the opened menu.
 *
 * Failing-first: written before the fix, against the unfixed code.
 */
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), getTokens: () => ({ session: true }) }));

const { accountPrimaryName, brandNameOf, emailLocalLabel } = await import("./accountDisplay");

// The production test account (Worker B, read-only census 2026-12-07):
// person "لونا اختبار", email luna.fihrist.test.20261206@example.com,
// store/brand "متجر اختبار لونا".
export const TEST_USER = {
  id: "440b0097-4031-4ee0-bbb7-11a889ebaa9c",
  full_name: "لونا اختبار",
  email: "luna.fihrist.test.20261206@example.com",
  tenants: [
    {
      id: "47f02b55-782b-4c74-9548-d2d71e98d2d4",
      name: "متجر اختبار لونا",
      slug: "mtjr-akhtbar-lwna",
      role_code: "owner",
    },
  ],
};

describe("brandNameOf", () => {
  it("answers with the active store/brand name, never the email", () => {
    expect(brandNameOf(TEST_USER)).toBe("متجر اختبار لونا");
  });

  it("answers null when the workspace cannot be resolved", () => {
    expect(brandNameOf({ ...TEST_USER, tenants: [] })).toBeNull();
    expect(brandNameOf({ ...TEST_USER, tenants: [TEST_USER.tenants[0], { ...TEST_USER.tenants[0], id: "t2" }] })).toBeNull();
    expect(brandNameOf(null)).toBeNull();
  });
});

describe("emailLocalLabel", () => {
  it("turns the email local part into spaced words, for last-resort use only", () => {
    expect(emailLocalLabel(TEST_USER)).toBe("luna fihrist test 20261206");
    expect(emailLocalLabel({ email: "h@example.com" })).toBe("h");
    expect(emailLocalLabel({})).toBe("");
  });
});

describe("accountPrimaryName", () => {
  it("shows the brand name as the primary label, not the email or the person's name", () => {
    expect(accountPrimaryName(TEST_USER)).toBe("متجر اختبار لونا");
  });

  it("falls back to the person's full name when there is no brand", () => {
    expect(
      accountPrimaryName({ full_name: "Hamed Adel", email: "h@example.com", tenants: [] }),
    ).toBe("Hamed Adel");
  });

  it("falls back to the email local part only as a last resort", () => {
    expect(
      accountPrimaryName({ email: "luna.fihrist.test.20261206@example.com", tenants: [] }),
    ).toBe("luna fihrist test 20261206");
  });

  it("never returns the email address itself", () => {
    expect(accountPrimaryName(TEST_USER)).not.toContain("@");
    expect(accountPrimaryName(TEST_USER)).not.toContain("luna.fihrist.test.20261206");
  });

  it("returns an empty string when nothing is known, never a placeholder", () => {
    expect(accountPrimaryName({})).toBe("");
    expect(accountPrimaryName(null)).toBe("");
  });
});
