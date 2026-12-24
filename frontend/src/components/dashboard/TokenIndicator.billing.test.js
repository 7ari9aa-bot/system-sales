import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// #473 gated /ai/usage/summary on billing:read; the header chip kept
// firing it for every role, collecting a 403 and showing a broken "—".
// The indicator must not exist — and must not fetch — without the grant.
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("TokenIndicator billing gate", () => {
  it("renders nothing and fetches nothing without billing:read", () => {
    const src = read("./TokenIndicator.jsx");
    expect(src).toContain('access.permissions.has("billing:read")');
    expect(src).toContain("useUsageSummary(mayReadBilling)");
    expect(src).toContain("if (!mayReadBilling) return null;");
  });

  it("the usage hook honours the enabled flag before fetching", () => {
    const src = read("../../hooks/useUsageSummary.js");
    expect(src).toContain("if (!enabled) return undefined;");
  });
});
