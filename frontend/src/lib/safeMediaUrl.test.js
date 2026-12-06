import { describe, it, expect } from "vitest";
import { isSafeMediaUrl, safeMediaUrl, isSafeMediaLink } from "./safeMediaUrl";

// Audit F22: a stored media URL is sender-controlled, so the render sites
// must allowlist the scheme — https: (the app's own signed URLs) and blob:
// (local upload previews) only. HTML escaping does not make javascript:
// safe; the scheme is the problem.
describe("isSafeMediaUrl", () => {
  it("accepts https and blob URLs", () => {
    expect(isSafeMediaUrl("https://cdn.example.com/m/1.jpg")).toBe(true);
    expect(isSafeMediaUrl("https://supabase.example.co/storage/v1/object/sign/x?token=1")).toBe(true);
    expect(isSafeMediaUrl("blob:https://app.example/1234-5678")).toBe(true);
  });

  it("rejects javascript:, data:, http: and arbitrary schemes", () => {
    for (const bad of [
      "javascript:alert(1)",
      "JaVaScRiPt:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "data:image/svg+xml,<svg onload=alert(1)>",
      "http://cdn.example.com/m/1.jpg",
      "vbscript:msgbox(1)",
      "s3://bucket/key",
      "ftp://example.com/x.jpg",
    ]) {
      expect(isSafeMediaUrl(bad)).toBe(false);
    }
  });

  it("rejects relative paths and unparseable strings", () => {
    for (const bad of ["/m/1.jpg", "m/1.jpg", "", " ", "https://", "https:evil", "blob:foo", null, undefined, 42, {}]) {
      expect(isSafeMediaUrl(bad)).toBe(false);
    }
  });

  it("safeMediaUrl returns the URL or null", () => {
    expect(safeMediaUrl("https://x/y.jpg")).toBe("https://x/y.jpg");
    expect(safeMediaUrl("javascript:alert(1)")).toBe(null);
  });
});

describe("isSafeMediaLink", () => {
  it("allows only https: for links opened in a new tab", () => {
    expect(isSafeMediaLink("https://x/y.pdf")).toBe(true);
    expect(isSafeMediaLink("blob:https://app/1")).toBe(false);
    expect(isSafeMediaLink("javascript:alert(1)")).toBe(false);
  });
});
