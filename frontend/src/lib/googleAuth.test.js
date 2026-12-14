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
  it("carries the chosen app, plan and country through the Google round-trip", () => {
    const url = googleAuthorizeUrl("/dashboard", null, "براند كوتون", { sector: "restaurant", plan: "pro", country: "SA" });
    const q = new URLSearchParams(url.split("?")[1]);
    expect(q.get("shop_name")).toBe("براند كوتون");
    expect(q.get("sector")).toBe("restaurant");
    expect(q.get("plan")).toBe("pro");
    expect(q.get("country")).toBe("SA");
  });
  it("omits blank app/plan/country values instead of sending empty params", () => {
    const url = googleAuthorizeUrl("/dashboard", null, "براند كوتون", { sector: "", plan: undefined, country: "  " });
    expect(url).not.toContain("sector=");
    expect(url).not.toContain("plan=");
    expect(url).not.toContain("country=");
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

  // Round 5, Tests-M3: the wiring checks below match source text, so
  // they normalise whitespace first — a prettier reflow must not break
  // them spuriously. They also assert only on the anchor / handler /
  // function they pin, never on the whole file: a whole-file
  // not.toContain("clearStoredScope") is a tripwire for any legitimate
  // future use elsewhere in the page.
  const squash = (text) => text.replace(/\s+/g, " ");

  it("Login no longer clears scope on the Google anchor click", () => {
    const source = readFileSync(pages.Login, "utf8");
    const anchor = source.match(/<a\s[^>]*href=\{googleAuthorizeUrl\(.*?\)\}[^>]*>/s);
    expect(anchor, "no Google authorize anchor found").not.toBeNull();
    expect(anchor[0]).not.toContain("clearStoredScope");
  });

  it("Register asks for the store name, then navigates without clearing scope", () => {
    const source = squash(readFileSync(pages.Register, "utf8"));
    // A BUTTON, not an anchor: no href to copy/middle-click past the
    // terms + shop-name gate. Offered on step 1 (entry) and finished
    // on the last step via handleGoogleSignup.
    expect(source).toContain("onClick={handleGoogleSignup}");
    expect(source).toContain("setViaGoogle(true); setStep(2);");
    // The wizard finishes Google signup on the LAST step, once the shop name
    // exists, and the chosen app + plan + country travel in the OAuth state
    // (the old step-1 call carried only the name and lost the sector).
    expect(source).toContain("googleAuthorizeUrl(setupDestination, undefined, shopData.shopName");
    expect(source).toContain("sector: vertical, plan, country: shopData.country");
    const handler = source.match(/const handleGoogleSignup = \(e\) => \{.*?\};/);
    expect(handler, "no handleGoogleSignup found").not.toBeNull();
    expect(handler[0]).toContain("shopName.trim()");
    expect(handler[0]).not.toContain("clearStoredScope()");
  });

  it("Register shows the Google no-store-name error it is redirected with", () => {
    const source = readFileSync(pages.Register, "utf8");
    expect(source).toContain("googleErrorMessage(window.location.search");
  });

  it("AuthContext consumes the marker on mount and clears only on a proven session", () => {
    const source = squash(readFileSync(pages.AuthContext, "utf8"));
    expect(source).toContain("consumeGoogleSignInMarker");
    expect(source).toContain(
      "useEffect(() => { googleSignInRef.current = consumeGoogleSignInMarker(); void checkUserAuth(); }, [checkUserAuth])"
    );
    // Round 5, UX-M5: the flag is captured synchronously at check start
    // (and the ref reset at once), and the clear in the checkUserAuth
    // success branch is gated on the CAPTURED value — never on a ref
    // read at completion, never unconditionally.
    expect(source).toContain("const wasGoogle = googleSignInRef.current;");
    expect(source).toContain("googleSignInRef.current = false;");
    expect(source).toContain("if (wasGoogle) {");
    const successClear = source.match(/if \(wasGoogle\) \{.*?clearStoredScope\(\);.*?\}/);
    expect(successClear, "no gated clear in checkUserAuth success").not.toBeNull();
  });

  it("AuthContext register clears the scope only after a proven sign-in", () => {
    const source = squash(readFileSync(pages.AuthContext, "utf8"));
    const register = source.match(/const register = useCallback\(async \(payload\) => \{.*?\}, \[adoptSession\]\);/);
    expect(register, "no register callback found").not.toBeNull();
    // The session is adopted (which clears the scope) only AFTER the
    // access_token check, not before the request; register itself never
    // clears directly (design elevation phase 1: one adoptSession path
    // for login/MFA/register/verify-email).
    const adoptAt = register[0].indexOf("adoptSession(data)");
    const tokenAt = register[0].indexOf("data?.access_token");
    expect(adoptAt).toBeGreaterThan(-1);
    expect(tokenAt).toBeGreaterThan(-1);
    expect(adoptAt).toBeGreaterThan(tokenAt);
    expect(register[0]).not.toContain("clearStoredScope()");
    const adopt = source.match(/const adoptSession = useCallback\(async \(pair\) => \{.*?\}, \[\]\);/);
    expect(adopt, "no adoptSession callback found").not.toBeNull();
    expect(adopt[0]).toContain("clearStoredScope()");
  });
});
