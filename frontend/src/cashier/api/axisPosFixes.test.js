import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

// A fresh intent per click defeats idempotency: a double tap or a retry
// after a lost response posts the money movement twice. These handlers must
// take their intent from the store, keyed by the request content.
describe("duplicate-submit intents", () => {
  it("cash movement and handover reuse one intent per content", () => {
    const src = read("../routes/_authed/pos.jsx");
    expect(src).not.toContain("newIntent()");
    expect(src).toContain('intentsRef.current.take("cash-movement"');
    expect(src).toContain('intentsRef.current.take("handover"');
    expect(src).toContain('intentsRef.current.done("cash-movement")');
    expect(src).toContain('intentsRef.current.done("handover")');
  });

  it("void reuses one intent per content, manager-PIN retry included", () => {
    const src = read("../routes/_authed/sales.index.jsx");
    expect(src).not.toContain("newIntent()");
    expect(src).toContain('intentsRef.current.take("void"');
    expect(src).toContain('intentsRef.current.done("void")');
  });
});

// No floating stat cards with gaps: one hairline-divided dense strip.
describe("sales log stat strip", () => {
  it("is a single bordered strip with hairline dividers, no card gaps/shadow", () => {
    const src = read("../routes/_authed/sales.index.jsx");
    expect(src).toContain('className="flex flex-wrap border border-[#eadfce] bg-white"');
    expect(src).toContain("border-s border-[#eadfce] px-4 py-2.5 first:border-s-0 sm:min-w-[170px]");
    expect(src).not.toContain("rounded-xl sm:min-w-[170px]");
  });
});
