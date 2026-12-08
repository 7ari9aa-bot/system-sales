import { describe, expect, it } from "vitest";
import { planProductEdit, productToForm } from "./productEdit";

// UX pass part 2, finding 5 (live 2026-12-08): a product created with cost 60
// and 4 pieces (1 per combination) reopened in the edit form with an EMPTY
// cost, total quantity 0 and 0 per combination, while inventory correctly
// showed 4 pieces / cost 240 / expected 440. The backend variant payload now
// carries unit_cost + stock; the form shape must carry both through, and a
// cost typed for a variant that has none must be planned, not discarded.
const created = {
  id: "p1", title: "قميص اختبار UX",
  variants: [
    { id: "v1", sku: "S1", price: "110.00", unit_cost: "60.00", stock: 1, option_values: { color: "أسود", size: "M" }, is_active: true },
    { id: "v2", sku: "S2", price: "110.00", unit_cost: "60.00", stock: 1, option_values: { color: "أسود", size: "L" }, is_active: true },
    { id: "v3", sku: "S3", price: "110.00", unit_cost: "60.00", stock: 1, option_values: { color: "أبيض", size: "M" }, is_active: true },
    { id: "v4", sku: "S4", price: "110.00", unit_cost: "60.00", stock: 1, option_values: { color: "أبيض", size: "L" }, is_active: true },
  ],
};

describe("product edit hydration: cost and quantities (finding 5)", () => {
  it("hydrates the model cost and every combination's stock", () => {
    const f = productToForm(created);
    expect(f.unitCost).toBe("60.00");
    expect(f.sellPrice).toBe("110.00"); // PR #165 price hydration must not regress
    expect(f.variants.map((v) => v.stock)).toEqual([1, 1, 1, 1]);
    expect(f.variants.reduce((s, v) => s + v.stock, 0)).toBe(4);
    expect(f.costLocked).toBe(true);
  });

  it("a variant with no recorded cost hydrates empty, never zero, and is not locked", () => {
    const f = productToForm({
      ...created,
      variants: created.variants.map((v) => ({ ...v, unit_cost: null, stock: 0 })),
    });
    expect(f.unitCost).toBe("");
    expect(f.costLocked).toBe(false);
    expect(f.variants.map((v) => v.stock)).toEqual([0, 0, 0, 0]);
  });

  it("an untouched edit plans no calls (hydrated cost/stock are display-only)", () => {
    const f = productToForm(created);
    expect(planProductEdit(f, structuredClone(f)).empty).toBe(true);
  });

  it("typing a cost for variants that have none plans a cost recording per variant", () => {
    const before = productToForm({
      ...created,
      variants: created.variants.map((v) => ({ ...v, unit_cost: null })),
    });
    const after = { ...structuredClone(before), unitCost: "60" };
    const plan = planProductEdit(before, after);
    expect(plan.empty).toBe(false);
    expect(plan.costChanges).toEqual([
      { id: "v1", unitCost: "60" }, { id: "v2", unitCost: "60" },
      { id: "v3", unitCost: "60" }, { id: "v4", unitCost: "60" },
    ]);
  });

  it("changing an already-recorded cost plans nothing: the books own it, not the form", () => {
    const before = productToForm(created);
    const after = { ...structuredClone(before), unitCost: "999" };
    expect(planProductEdit(before, after).costChanges).toEqual([]);
  });
});
