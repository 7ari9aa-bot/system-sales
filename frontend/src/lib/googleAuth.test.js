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
  it("never invents a visitor id for an untracked browser", () => {
    expect(googleAuthorizeUrl("/inbox", null)).not.toContain("visitor_id");
  });
});

describe("googleErrorMessage", () => {
  it("explains each Google failure in both languages", () => {
    expect(googleErrorMessage("?error=google_mfa_required", "ar")).toContain("خطوتين");
    expect(googleErrorMessage("?error=google_mfa_required", "en")).toContain("two-step");
    expect(googleErrorMessage("?error=google_email_unverified", "en")).toContain("not verified");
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
 */
describe("Google sign-in clears the stored workspace scope", () => {
  const pages = {
    Login: new URL("../pages/Login.jsx", import.meta.url),
    Register: new URL("../pages/Register.jsx", import.meta.url),
  };

  it.each(Object.entries(pages))("%s clears scope on the Google anchor", (_name, url) => {
    const source = readFileSync(url, "utf8");
    // The anchor that links out to Google authorize...
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    // ...must clear the stored scope when clicked, and import the clearer.
    expect(anchor[0]).toContain("onClick={clearStoredScope}");
    expect(source).toMatch(/import\s*\{\s*clearStoredScope\s*\}\s*from\s*"@\/lib\/api"/);
  });
});
