import { describe, expect, it } from "vitest";
import { groupHits, hrefForRow, matchPages, palettePages } from "./commandPaletteModel";

const t = (key, fallback) => (typeof fallback === "string" ? fallback : key);

describe("palette page index", () => {
  it("mirrors the sidebar destinations, apparel entries apparel-only", () => {
    const apparel = palettePages({ t, apparel: true, marketingGate: null, isPlatformAdmin: false });
    const tos = apparel.map((page) => page.to);
    expect(tos).toContain("/dashboard");
    expect(tos).toContain("/orders");
    expect(tos).toContain("/cashier/pos");
    expect(tos).toContain("/cashier/inventory/warehouses");
    expect(tos).toContain("/brand-marketing");
    expect(tos).not.toContain("/owner");
    // The customer account is the customer profile, not a destination.
    expect(tos).not.toContain("/customers/account");

    const other = palettePages({ t, apparel: false, marketingGate: null, isPlatformAdmin: true });
    expect(other.map((page) => page.to)).not.toContain("/orders");
    expect(other.map((page) => page.to)).not.toContain("/brand-marketing");
    expect(other.map((page) => page.to)).toContain("/owner");
  });

  it("plan-locked marketing shows the lock plan and routes to plans", () => {
    const pages = palettePages({
      t,
      apparel: true,
      marketingGate: {
        locked: true,
        label: "الأعمال",
        color: { bg: "#fdf0d5", fg: "#b45309", border: "#fcd34d" },
        billingUrl: "/settings/plan?tab=compare&plan=business",
      },
      isPlatformAdmin: false,
    });
    const locked = pages.find((page) => page.locked);
    expect(locked.planLabel).toBe("الأعمال");
    expect(hrefForRow({ kind: "page", page: locked })).toContain("/settings/plan");
  });

  it("matches pages with Arabic folding (ة/ه, tashkeel)", () => {
    const pages = [{ to: "/x", label: "حقيبة اليد" }, { to: "/y", label: "المخزون" }];
    expect(matchPages(pages, "حقيبه").map((p) => p.to)).toEqual(["/x"]);
    expect(matchPages(pages, "")).toHaveLength(2);
  });
});

describe("grouped server hits", () => {
  it("groups in shelf-first order; capped only when the server says more exist", () => {
    const hits = [
      { entity_type: "conversation", entity_id: "c1", title: "أ" },
      { entity_type: "product", entity_id: "p1", title: "ب" },
      { entity_type: "product", entity_id: "p2", title: "ج" },
      { entity_type: "order", entity_id: "o1", title: "ORD-1", group_truncated: true },
    ];
    const groups = groupHits(hits, 2);
    expect(groups.map((g) => g.type)).toEqual(["product", "order", "conversation"]);
    // Exactly filling the cap is complete, not capped.
    expect(groups[0].capped).toBe(false);
    expect(groups[1].capped).toBe(true);
  });

  it("rows open the entity itself", () => {
    expect(hrefForRow({ kind: "hit", hit: { entity_type: "order", entity_id: "o 1" } })).toBe(
      "/orders?order=o%201",
    );
    expect(
      hrefForRow({ kind: "hit", hit: { entity_type: "conversation", entity_id: "c1" } }),
    ).toBe("/inbox?conversation=c1");
  });
});
