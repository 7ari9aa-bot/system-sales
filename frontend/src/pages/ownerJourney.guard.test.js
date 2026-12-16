// @vitest-environment node
/**
 * Owner-journey guards (Review Team 3, product/UX): the first-run and
 * recovery paths must never dead-end a non-technical owner.
 *
 * - Dashboard cards must not link to "/ai": that path redirects OUT of the
 *   app to the marketing /assistant page. Approvals live at /settings/agents,
 *   the AI-orders card at /sales-assistant (landed destinations).
 * - A login refused as unverified / unknown must offer the next step
 *   (enter the code / create an account), not just a sentence.
 * - Google signup must not bypass the terms the email path enforces, and
 *   the terms themselves must be readable (real links).
 * - A "coming soon" app must not promise a launch email nobody sends.
 * - Setup-checklist cards must land on the current settings pages, not
 *   legacy/redirect hops.
 */
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const src = (rel) => fs.readFileSync(path.join(process.cwd(), "src", rel), "utf8");

describe("dashboard destinations stay inside the app", () => {
  it.each([
    "apparel/dashboard/components/ApparelNeedsAttention.jsx",
    "components/dashboard/sections/NeedsAttention.jsx",
    "components/dashboard/sections/BusinessPulse.jsx",
  ])("%s does not link to the marketing /ai redirect", (file) => {
    expect(src(file)).not.toMatch(/to[=:]\s*["']\/ai["']/);
    // Landed in-app destinations: approvals /settings/agents, AI orders
    // /sales-assistant — either is inside the app, /ai is not.
    expect(src(file)).toMatch(/\/settings\/agents|\/sales-assistant/);
  });
});

describe("login recovery is actionable", () => {
  const login = src("pages/Login.jsx");
  it("offers the verification-code screen when the email is unverified", () => {
    expect(login).toContain("email_not_verified");
    expect(login).toContain("/verify-email?email=");
  });
  it("offers account creation when no account exists", () => {
    expect(login).toContain("account_not_found");
  });
  it("announces the error to assistive tech", () => {
    expect(login).toMatch(/auth-error" role="alert"/);
  });
});

describe("signup terms apply to every path and are readable", () => {
  const register = src("pages/Register.jsx");
  it("links the terms and privacy pages", () => {
    // Landed shape: localized legal URLs from planCatalogue.legalUrls.
    expect(register).toContain("href={legal.terms}");
    expect(register).toContain("href={legal.privacy}");
  });
  it("checks terms before leaving for Google", () => {
    const google = register.slice(register.indexOf("handleGoogleSignup"), register.indexOf("nextFromIdentity"));
    expect(google).toContain("if (!terms)");
  });
});

describe("coming-soon apps make no false promise", () => {
  it("does not promise a launch email", () => {
    const grid = src("components/auth/VerticalCardGrid.jsx");
    expect(grid).not.toContain("سنرسل لك بريداً");
    expect(grid).not.toContain("we'll email you");
  });
});

describe("setup checklist lands on current pages", () => {
  const setup = src("pages/SetupChecklist.jsx");
  it("whatsapp goes to the redesign channels page", () => {
    expect(setup).toContain('to: "/settings/channels"');
    expect(setup).not.toContain("/settings/channels/whatsapp");
  });
  it("cashier PIN goes straight to staff, not a redirect hop", () => {
    expect(setup).toContain('to: "/settings/staff/pin"');
    expect(setup).not.toContain("/settings/pos/pos-settings");
  });
});
