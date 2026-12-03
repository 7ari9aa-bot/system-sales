import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { INVENTORY_WRITE, mayWrite } from "@/cashier/lib/usePermissions";

// The cashier screens drew every write control for everyone, so a staff member pressed «حفظ» and
// the API answered 403 (measured live: POST /inventory/movements 403). The screen must read the
// same grant the server does — /roles/me — and never treat an unknown answer as denial.
const read = (rel) => readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");
const hook = read("cashier/lib/usePermissions.js");
const panel = read("cashier/components/inventory/QuickEditPanel.jsx");
const router = readFileSync(new URL("../../../../backend/app/modules/inventory/router.py", import.meta.url), "utf8");

const grant = (...codes) => ({ roleCode: "staff", permissions: new Set(codes) });

describe("who may write stock from the cashier", () => {
  it("allows a member holding the code the route is gated by", () => {
    expect(INVENTORY_WRITE).toBe("inventory:write");
    expect(mayWrite(grant("inventory:write"), INVENTORY_WRITE)).toBe(true);
  });

  it("refuses a member without it", () => {
    expect(mayWrite(grant("inventory:read"), INVENTORY_WRITE)).toBe(false);
    expect(mayWrite(grant(), INVENTORY_WRITE)).toBe(false);
  });

  it("does not read an unknown answer as denial", () => {
    // Still loading, or /roles/me failed on a flaky network: the server's 403 decides, not a guess.
    expect(mayWrite(null, INVENTORY_WRITE)).toBe(true);
    expect(mayWrite({ unknown: true }, INVENTORY_WRITE)).toBe(true);
  });

  it("reads the grant from the one source the Settings Center already reads", () => {
    expect(hook).toMatch(/import \{ loadSettingsAccess \} from "@\/lib\/settingsAccess"/);
    expect(hook).toMatch(/loadSettingsAccess\(\)/);
    expect(hook).toMatch(/setAccess\(\{ unknown: true \}\)/);
  });
});

describe("the stock edit panel", () => {
  it("asks the same permission the inventory route requires", () => {
    expect(router).toContain('require_permission("inventory:write")');
    expect(panel).toMatch(/mayWrite\(access, INVENTORY_WRITE\)/);
  });

  it("disables both inputs and the save button when the grant is missing", () => {
    const disabled = panel.match(/disabled=\{!canWrite\}/g) ?? [];
    expect(disabled.length).toBe(2); // price input, stock input
    expect(panel).toMatch(/disabled=\{busy \|\| !canWrite\}/);
  });

  it("says why instead of failing silently", () => {
    expect(panel).toMatch(/data-testid="quick-edit-readonly"/);
    expect(panel).toMatch(/inventory:write/);
  });
});
