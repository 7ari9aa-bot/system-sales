import { describe, it, expect } from "vitest";
import ar from "./ar";
import en from "./en";

// Round 5, UX-H1: every seeded role code must have a workspace.role.*
// label in both languages. The seeded roles are exactly owner / manager /
// staff / cashier (backend/scripts/provision.py ROLES); `staff` was missing, so
// every staff member's role rendered as the raw key
// `workspace.role.staff` — t() falls back to the key itself — in the
// overview roster, the owner row and every switcher row.
const SEEDED_ROLES = ["owner", "manager", "staff", "cashier"];

describe("workspace.role.* covers every seeded role", () => {
  it.each(SEEDED_ROLES)("ar has workspace.role.%s", (code) => {
    expect(ar[`workspace.role.${code}`]).toBeTruthy();
    expect(ar[`workspace.role.${code}`]).not.toBe(`workspace.role.${code}`);
  });

  it.each(SEEDED_ROLES)("en has workspace.role.%s", (code) => {
    expect(en[`workspace.role.${code}`]).toBeTruthy();
    expect(en[`workspace.role.${code}`]).not.toBe(`workspace.role.${code}`);
  });
});
