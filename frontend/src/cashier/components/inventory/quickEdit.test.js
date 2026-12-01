import { describe, expect, it } from "vitest";
import { draftFromVariants, parsePrice, parseStock, planQuickEdit, stockMove } from "./quickEdit";

const variants = [
  { id: "v1", color: "أسود", size: "M", sellPrice: 250, stock: 3 },
  { id: "v2", color: "أسود", size: "L", sellPrice: 250, stock: 9 },
];

describe("the quick edit of a price and a stock from the stock screen", () => {
  it("starts every size from what the shop actually has", () => {
    expect(draftFromVariants(variants)).toEqual({
      v1: { price: "250", stock: "3" },
      v2: { price: "250", stock: "9" },
    });
  });

  it("sends only the size that changed, not the whole run", () => {
    const draft = draftFromVariants(variants);
    draft.v2.price = "275";
    const plan = planQuickEdit(variants, draft);
    expect(plan.priceChanges).toEqual([{ variantId: "v2", price: 275 }]);
    expect(plan.stockMoves).toEqual([]);
    expect(plan.errors).toEqual([]);
  });

  it("treats an unchanged form as nothing to do, not as an error", () => {
    const plan = planQuickEdit(variants, draftFromVariants(variants));
    expect(plan.empty).toBe(true);
    expect(plan.errors).toEqual([]);
  });

  it("reads a price with a comma or decimals the way the owner types it", () => {
    expect(parsePrice("1,250.50")).toBe(1250.5);
    expect(parsePrice(" 300 ")).toBe(300);
    expect(parsePrice("")).toBeNull();
    expect(parsePrice("abc")).toBeNull();
    expect(parsePrice("0")).toBeNull();
    expect(parsePrice("-5")).toBeNull();
  });

  it("refuses a fractional or negative stock before any request", () => {
    expect(parseStock("12")).toBe(12);
    expect(parseStock("0")).toBe(0);
    expect(parseStock("1.5")).toBeNull();
    expect(parseStock("-1")).toBeNull();
    expect(parseStock("")).toBeNull();
    const draft = draftFromVariants(variants);
    draft.v1.stock = "1.5";
    const plan = planQuickEdit(variants, draft);
    expect(plan.stockMoves).toEqual([]);
    expect(plan.errors[0]).toMatchObject({ variantId: "v1", field: "stock" });
    expect(plan.errors[0].message).toContain("أسود / M");
  });

  it("sets a higher or lower balance with adjust, because adjust means 'be this number'", () => {
    expect(stockMove(3, 8)).toEqual({ direction: "adjust", quantity: 8 });
    expect(stockMove(9, 2)).toEqual({ direction: "adjust", quantity: 2 });
    expect(stockMove(9, 9)).toBeNull();
  });

  it("reaches zero with an out of what is left, since the server refuses a zero adjust", () => {
    expect(stockMove(4, 0)).toEqual({ direction: "out", quantity: 4 });
    // Nothing left to take out: already zero, so nothing to send.
    expect(stockMove(0, 0)).toBeNull();
  });

  it("names the size in the error so the owner knows which row to fix", () => {
    const draft = draftFromVariants(variants);
    draft.v2.price = "";
    const plan = planQuickEdit(variants, draft);
    expect(plan.errors).toHaveLength(1);
    expect(plan.errors[0].message).toContain("أسود / L");
  });

  it("carries a price change and a stock change for the same size in one save", () => {
    const draft = draftFromVariants(variants);
    draft.v1.price = "199.99";
    draft.v1.stock = "0";
    const plan = planQuickEdit(variants, draft);
    expect(plan.priceChanges).toEqual([{ variantId: "v1", price: 199.99 }]);
    expect(plan.stockMoves).toEqual([{ variantId: "v1", direction: "out", quantity: 3 }]);
    expect(plan.empty).toBe(false);
  });

  it("does not report a rounding noise as a price change", () => {
    const draft = draftFromVariants(variants);
    draft.v1.price = "250.00";
    expect(planQuickEdit(variants, draft).priceChanges).toEqual([]);
  });
});
