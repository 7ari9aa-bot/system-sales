/**
 * UX contracts (Review Team 2, product/UX pass): the promises the interface
 * makes to a non-technical shop owner, pinned at source level because each
 * one broke silently before:
 * - a dashboard link must land inside the dashboard, never on a marketing
 *   page or a 404 ("/ai" → marketing /assistant, "/inventory/import" → 404);
 * - the Help menu items must do what their labels say;
 * - Google sign-up must not bypass the terms the form enforces, and the
 *   terms themselves must be readable before agreeing;
 * - a "coming soon" app must not promise an email nobody collects;
 * - back/forward arrows must point back/forward in RTL and LTR alike;
 * - Arabic labels are Arabic (no English product jargon in the nav);
 * - errors are shown in the app's own surface, never a browser alert();
 * - the setup checklist points at the new settings shell and names the
 *   manager PIN what it is.
 */
import { describe, expect, test } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(SRC, rel), "utf8");

describe("dashboard links land inside the dashboard", () => {
  const files = [
    "apparel/dashboard/components/ApparelNeedsAttention.jsx",
    "components/dashboard/sections/BusinessPulse.jsx",
    "components/dashboard/sections/NeedsAttention.jsx",
    "cashier/components/products/ProductsCatalogPage.jsx",
  ];
  test.each(files)("%s has no dead/marketing target", (file) => {
    const source = read(file);
    expect(source).not.toContain('"/ai"');
    expect(source).not.toContain('"/inventory/import"');
  });
});

describe("help menu does what its labels say", () => {
  const header = read("components/dashboard/Header.jsx");
  test("support reaches support, not a settings page", () => {
    expect(header).toContain('to: "/support#contact"');
    expect(header).not.toContain("mailto:support@fihrist.world");
    expect(header).not.toContain('to: "/settings/security"');
  });
  test("no two help items share a React key target", () => {
    const targets = [...header.matchAll(/\{ id: "(\w+)", (?:to|href): "([^"]+)"/g)].map((m) => m[2]);
    expect(new Set(targets).size).toBe(targets.length);
  });
});

describe("signup terms", () => {
  const register = read("pages/Register.jsx");
  test("the terms and privacy policy are readable before agreeing", () => {
    // Landed shape: localized legal URLs from planCatalogue.legalUrls.
    expect(register).toContain("href={legal.terms}");
    expect(register).toContain("href={legal.privacy}");
  });
  test("Google sign-up enforces the same terms checkbox", () => {
    const google = register.slice(register.indexOf("handleGoogleSignup"));
    expect(google.slice(0, 900)).toContain("if (!terms)");
  });
});

test("coming-soon apps promise no email nobody collects", () => {
  const grid = read("components/auth/VerticalCardGrid.jsx");
  expect(grid).not.toContain("سنرسل لك بريداً عند الإطلاق");
  expect(grid).not.toContain("we'll email you at launch");
});

describe("direction arrows", () => {
  test.each([
    ["pages/Register.jsx", '<ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180"'],
    // NewApp back button is a DsButton now: its gap replaces ml-1.
    ["pages/NewApp.jsx", '<ArrowLeft className="h-4 w-4 rtl:rotate-180"'],
  ])("%s back arrow points back in both directions", (file, arrow) => {
    const source = read(file);
    expect(source).toContain(arrow);
    expect(source).not.toContain(arrow.replace("ArrowLeft", "ArrowRight"));
  });
  test("setup checklist forward chevron points forward in both directions", () => {
    const source = read("pages/SetupChecklist.jsx");
    expect(source).toContain("ArrowRight");
    expect(source).not.toContain('<ArrowLeft className="h-4 w-4 shrink-0 text-muted-foreground rtl:rotate-180"');
  });
});

test("arabic nav labels are arabic", () => {
  const ar = read("lib/i18n/ar.js");
  const value = ar.match(/"nav\.salesAssistant": "([^"]+)"/)?.[1] ?? "";
  expect(value).toMatch(/[\u0600-\u06FF]/);
});

test("customer drawer errors never use browser alert", () => {
  expect(read("components/customers/CustomerDrawer.jsx")).not.toContain("alert(");
});

describe("setup checklist", () => {
  const setup = read("pages/SetupChecklist.jsx");
  test("points at the new settings shell", () => {
    expect(setup).not.toContain("/settings/store/brand-identity");
    expect(setup).not.toContain("/settings/pos/pos-settings");
    expect(setup).not.toContain("/settings/channels/whatsapp");
  });
  test("names the manager PIN what it is", () => {
    expect(setup).not.toContain("ليفتح كل كاشير ورديته برقمه");
  });
});
