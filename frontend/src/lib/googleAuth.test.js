import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { googleAuthorizeUrl, googleErrorMessage } from "./googleAuth";

describe("googleAuthorizeUrl", () => {
  it("is the bare link when there is nothing to carry", () => {
    expect(googleAuthorizeUrl("/dashboard", null)).toBe("/api/v1/auth/google/authorize");
  });
  it("carries the page to resume and the tracked visitor", () => {
    const url = googleAuthorizeUrl("/orders?tab=open", "v-abc12345");
    const q = new URLSearchParams(url.split("?")[1]);
    expect(q.get("returnTo")).toBe("/orders?tab=open");
    expect(q.get("visitor_id")).toBe("v-abc12345");
  });
  it("carries the store name a new account will be created under", () => {
    const url = googleAuthorizeUrl("/dashboard", "v-abc12345", "  براند كوتون ");
    const q = new URLSearchParams(url.split("?")[1]);
    expect(q.get("shop_name")).toBe("براند كوتون");
  });
  it("never invents a visitor id for an untracked browser", () => {
    expect(googleAuthorizeUrl("/inbox", null)).not.toContain("visitor_id");
  });
  it("never sends a blank store name", () => {
    expect(googleAuthorizeUrl("/dashboard", null, "   ")).not.toContain("shop_name");
  });
});

describe("googleErrorMessage", () => {
  it("explains each Google failure in both languages", () => {
    expect(googleErrorMessage("?error=google_mfa_required", "ar")).toContain("خطوتين");
    expect(googleErrorMessage("?error=google_mfa_required", "en")).toContain("two-step");
    expect(googleErrorMessage("?error=google_email_unverified", "en")).toContain("not verified");
  });
  it("tells a new Google account to supply its store name on the sign-up page", () => {
    expect(googleErrorMessage("?error=google_store_name_required", "ar")).toContain("اسم المحل");
    expect(googleErrorMessage("?error=google_store_name_required", "en")).toContain("shop / brand name");
  });
  it("ignores errors that are not Google's", () => {
    expect(googleErrorMessage("?error=something_else", "ar")).toBe("");
    expect(googleErrorMessage("", "ar")).toBe("");
  });
});


/**
 * Google sign-in/sign-up must forget the stored workspace scope: the
 * Google path never runs AuthContext login/verifyMfa/register, so a plain
 * <a> to Google authorize would carry the previous account's workspace
 * into the new session. The anchor itself must clear the scope on click.
 * The clearing function is covered behaviourally in workspaceScope.test.js
 * ("clearStoredScope forgets the workspace and the branch"); this pins the
 * wiring, which a render test cannot see (onClick leaves no HTML trace).
 *
 * The sign-up anchor goes through handleGoogleSignup instead of clearing
 * the scope directly: a Google sign-up with no store name is refused
 * server-side rather than named after the email, so the page asks for the
 * name before leaving for Google — and the handler still clears the scope
 * before navigating.
 */
describe("Google sign-in clears the stored workspace scope", () => {
  const pages = {
    Login: new URL("../pages/Login.jsx", import.meta.url),
    Register: new URL("../pages/Register.jsx", import.meta.url),
  };

  it("Login clears scope on the Google anchor", () => {
    const source = readFileSync(pages.Login, "utf8");
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    expect(anchor[0]).toContain("onClick={clearStoredScope}");
    expect(source).toMatch(/import\s*\{\s*clearStoredScope\s*\}\s*from\s*"@\/lib\/api"/);
  });

  it("Register asks for the store name, then clears scope on the Google anchor", () => {
    const source = readFileSync(pages.Register, "utf8");
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    expect(anchor[0]).toContain("onClick={handleGoogleSignup}");
    expect(source).toMatch(/googleAuthorizeUrl\(safeReturnTo\(\),\s*undefined,\s*shopName\)/);
    const handler = source.match(/const handleGoogleSignup = \(e\) => \{[\s\S]*?\n  \};/);
    expect(handler, "no handleGoogleSignup found").not.toBeNull();
    expect(handler[0]).toContain("shopName.trim()");
    expect(handler[0]).toContain("clearStoredScope()");
  });
});
