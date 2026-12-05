import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { readFileSync } from "node:fs";
import { googleAuthorizeUrl, googleErrorMessage, consumeGoogleSignInMarker } from "./googleAuth";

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
 * Google sign-in/sign-up must forget the stored workspace scope — but only
 * AFTER the sign-in is proven. The old wiring cleared it on the anchor
 * click, which wiped a legitimate remembered workspace on a mere cancelled
 * attempt (and on a Google sign-up refused server-side for a missing store
 * name). The proven point is the landing: the backend's callback redirect
 * carries google_signed_in=1 on success only, AuthContext consumes it once
 * on mount, and the scope is cleared only after the session it proves is
 * confirmed. A returning session lands with no marker and keeps its
 * remembered workspace.
 *
 * The clearing function itself is covered behaviourally in
 * workspaceScope.test.js ("clearStoredScope forgets the workspace and the
 * branch"); this pins the helper and the wiring, which a render test
 * cannot see (an onClick leaves no HTML trace, and the mount effect
 * leaves none either).
 */
describe("consumeGoogleSignInMarker", () => {
  const replaceCalls = [];

  beforeEach(() => {
    replaceCalls.length = 0;
    // vitest runs in node: stub just enough of window for the strip.
    globalThis.window = {
      location: { search: "", pathname: "/dashboard", hash: "" },
      history: { replaceState: (...args) => replaceCalls.push(args) },
    };
  });

  afterEach(() => {
    delete globalThis.window;
  });

  it("detects the marker and strips it from the URL once", () => {
    expect(consumeGoogleSignInMarker("?google_signed_in=1")).toBe(true);
    expect(replaceCalls).toHaveLength(1);
    expect(replaceCalls[0][2]).toBe("/dashboard");
    // Second consume finds nothing: the clear never replays.
    expect(consumeGoogleSignInMarker("")).toBe(false);
    expect(replaceCalls).toHaveLength(1);
  });

  it("keeps other query params and the hash", () => {
    globalThis.window.location = {
      search: "?tab=open&google_signed_in=1",
      pathname: "/orders",
      hash: "#top",
    };
    expect(consumeGoogleSignInMarker()).toBe(true);
    expect(replaceCalls[0][2]).toBe("/orders?tab=open#top");
  });

  it("ignores a missing marker and any other value", () => {
    expect(consumeGoogleSignInMarker("")).toBe(false);
    expect(consumeGoogleSignInMarker("?google_signed_in=0")).toBe(false);
    expect(consumeGoogleSignInMarker("?google_signed_in=yes")).toBe(false);
    expect(replaceCalls).toHaveLength(0);
  });
});

describe("Google sign-in clears the stored workspace scope only after it is proven", () => {
  const pages = {
    Login: new URL("../pages/Login.jsx", import.meta.url),
    Register: new URL("../pages/Register.jsx", import.meta.url),
    AuthContext: new URL("./AuthContext.jsx", import.meta.url),
  };

  it("Login no longer clears scope on the Google anchor click", () => {
    const source = readFileSync(pages.Login, "utf8");
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    expect(anchor[0]).not.toContain("clearStoredScope");
    expect(source).not.toContain("clearStoredScope");
  });

  it("Register asks for the store name, then navigates without clearing scope", () => {
    const source = readFileSync(pages.Register, "utf8");
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    expect(anchor[0]).toContain("onClick={handleGoogleSignup}");
    expect(source).toMatch(/googleAuthorizeUrl\(safeReturnTo\(\),\s*undefined,\s*shopName\)/);
    const handler = source.match(/const handleGoogleSignup = \(e\) => \{[\s\S]*?\n  \};/);
    expect(handler, "no handleGoogleSignup found").not.toBeNull();
    expect(handler[0]).toContain("shopName.trim()");
    expect(handler[0]).not.toContain("clearStoredScope()");
    expect(source).not.toContain("clearStoredScope");
  });

  it("AuthContext consumes the marker on mount and clears only on a proven session", () => {
    const source = readFileSync(pages.AuthContext, "utf8");
    expect(source).toContain("consumeGoogleSignInMarker");
    const mount = source.match(
      /useEffect\(\(\) => \{\s*googleSignInRef\.current = consumeGoogleSignInMarker\(\);\s*void checkUserAuth\(\);\s*\}, \[checkUserAuth\]\)/
    );
    expect(mount, "no mount effect consuming the marker found").not.toBeNull();
    // The clear sits inside the checkUserAuth success branch, gated on the
    // ref — never in the mount effect itself, never unconditionally.
    expect(source).toContain("if (googleSignInRef.current) {");
    expect(source).toContain("googleSignInRef.current = false;");
    const successClear = source.match(
      /if \(googleSignInRef\.current\) \{[\s\S]*?clearStoredScope\(\);[\s\S]*?\}/
    );
    expect(successClear, "no gated clear in checkUserAuth success").not.toBeNull();
  });
});
