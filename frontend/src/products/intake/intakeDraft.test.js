import { describe, expect, it } from "vitest";
import {
  MAX_INTAKE_PIECES,
  buildIntakePayload,
  buildVariants,
  emptyIntakeDraft,
  newProductHref,
  parseSizeRun,
  stepErrorKey,
  totalPieces,
  validateIntake,
  variantSku,
} from "./intakeDraft";

/** A draft that passes validation, so each test changes one thing. */
const goodDraft = () => ({
  ...emptyIntakeDraft(),
  name: "قميص كتان",
  sellPrice: "450",
  rows: [
    { size: "S", qty: 2 },
    { size: "M", qty: 3 },
  ],
});

describe("the size line a person types with one thumb", () => {
  it("reads sizes with their quantities", () => {
    expect(parseSizeRun("S 2 M 3 L 4")).toEqual([
      { size: "S", qty: 2 },
      { size: "M", qty: 3 },
      { size: "L", qty: 4 },
    ]);
  });

  it("accepts the separators people actually type", () => {
    expect(parseSizeRun("S:2, M:3، L-4")).toEqual([
      { size: "S", qty: 2 },
      { size: "M", qty: 3 },
      { size: "L", qty: 4 },
    ]);
  });

  it("gives a bare size the default quantity instead of dropping it", () => {
    expect(parseSizeRun("S M L")).toEqual([
      { size: "S", qty: 1 },
      { size: "M", qty: 1 },
      { size: "L", qty: 1 },
    ]);
  });

  it("keeps one row per size: a repeated size takes the last quantity", () => {
    expect(parseSizeRun("M 2 M 5")).toEqual([{ size: "M", qty: 5 }]);
  });

  it("returns nothing for an empty line rather than a phantom size", () => {
    expect(parseSizeRun("   ")).toEqual([]);
  });
});

describe("the variants the server receives", () => {
  it("builds one variant per size when the product has no colour", () => {
    const variants = buildVariants({ ...goodDraft(), skuBase: "SHIRT" });
    expect(variants).toHaveLength(2);
    expect(variants.map((v) => v.size)).toEqual(["S", "M"]);
    expect(variants.every((v) => v.color === "")).toBe(true);
    expect(variants.map((v) => v.sku)).toEqual(["SHIRT-0101", "SHIRT-0102"]);
    expect(variants.map((v) => v.stock)).toEqual([2, 3]);
  });

  it("multiplies the size rows across the chosen colours", () => {
    const variants = buildVariants({ ...goodDraft(), skuBase: "SHIRT", colours: ["أسود", "أبيض"] });
    expect(variants).toHaveLength(4);
    expect(variants.map((v) => `${v.color}/${v.size}`)).toEqual([
      "أسود/S",
      "أسود/M",
      "أبيض/S",
      "أبيض/M",
    ]);
    // نفس المقاس في لونين ما ياخدش نفس الكود.
    expect(new Set(variants.map((v) => v.sku)).size).toBe(4);
  });

  it("carries the sell price and the alert threshold onto every variant", () => {
    const variants = buildVariants({ ...goodDraft(), sellPrice: "450", threshold: "2" });
    expect(variants.every((v) => v.sellPrice === 450)).toBe(true);
    expect(variants.every((v) => v.reorderLevel === "2")).toBe(true);
  });

  it("names a product with no size at all instead of saving an empty one", () => {
    const variants = buildVariants({ ...emptyIntakeDraft(), sellPrice: "100", rows: [{ size: "", qty: 1 }] });
    expect(variants).toHaveLength(1);
    expect(variants[0].size).toBe("مقاس موحد");
  });

  it("pads the sku parts so the codes sort the way a shopkeeper reads them", () => {
    expect(variantSku("A", 1, 1)).toBe("A-0101");
    expect(variantSku("A", 12, 3)).toBe("A-1203");
    expect(variantSku("", 1, 1)).toBe("SKU-0101");
  });
});

describe("what blocks a save", () => {
  it("accepts a complete draft", () => {
    expect(validateIntake(goodDraft())).toEqual({ ok: true, errors: {} });
  });

  it("refuses a nameless product", () => {
    expect(validateIntake({ ...goodDraft(), name: "  " }).errors.name).toBe("name_required");
  });

  it("refuses a price of zero or nothing", () => {
    expect(validateIntake({ ...goodDraft(), sellPrice: "" }).errors.sellPrice).toBe("price_required");
    expect(validateIntake({ ...goodDraft(), sellPrice: "0" }).errors.sellPrice).toBe("price_required");
  });

  it("refuses a negative cost but allows an empty one", () => {
    expect(validateIntake({ ...goodDraft(), unitCost: "-5" }).errors.unitCost).toBe("cost_invalid");
    expect(validateIntake({ ...goodDraft(), unitCost: "" }).errors.unitCost).toBeUndefined();
  });

  it("refuses a product with no sizes, or sizes with no pieces", () => {
    expect(validateIntake({ ...goodDraft(), rows: [] }).errors.rows).toBe("sizes_required");
    expect(validateIntake({ ...goodDraft(), rows: [{ size: "S", qty: 0 }] }).errors.rows).toBe(
      "quantity_required",
    );
  });

  it("refuses a quantity that is clearly a typo", () => {
    const huge = { ...goodDraft(), rows: [{ size: "S", qty: MAX_INTAKE_PIECES + 1 }] };
    expect(validateIntake(huge).errors.rows).toBe("quantity_too_large");
  });

  it("counts the pieces across every size", () => {
    expect(totalPieces(goodDraft())).toBe(5);
    expect(totalPieces(emptyIntakeDraft())).toBe(0);
  });
});

describe("the payload that goes to the same save path as the desktop form", () => {
  it("carries the fields the product endpoint reads", () => {
    const payload = buildIntakePayload({ ...goodDraft(), unitCost: "200", threshold: "2" });
    expect(payload.name).toBe("قميص كتان");
    expect(payload.threshold).toBe("2");
    expect(payload.unitCost).toBe(200);
    expect(payload.variants).toHaveLength(2);
    expect(payload.warehouses).toEqual([]);
  });

  it("keeps the retry key so a dropped connection does not create a second product", () => {
    const draft = { ...goodDraft(), idempotencyKey: "intake-1" };
    expect(buildIntakePayload(draft).idempotencyKey).toBe("intake-1");
    expect(buildIntakePayload(draft, { idempotencyKey: "intake-2" }).idempotencyKey).toBe("intake-2");
  });

  it("sends no cost at all when the field was left alone", () => {
    expect(buildIntakePayload(goodDraft()).unitCost).toBeNull();
  });
});

describe("what each step refuses to move past", () => {
  it("step one stops on a missing name or price, not on missing sizes", () => {
    const noSizes = { ...goodDraft(), rows: [] };
    expect(stepErrorKey(noSizes, 0)).toBeNull();
    expect(stepErrorKey({ ...goodDraft(), name: "" }, 0)).toBe("name_required");
    expect(stepErrorKey({ ...goodDraft(), sellPrice: "0" }, 0)).toBe("price_required");
  });

  it("step two stops on sizes or quantities, not on a price already given", () => {
    expect(stepErrorKey({ ...goodDraft(), rows: [] }, 1)).toBe("sizes_required");
    expect(stepErrorKey({ ...goodDraft(), rows: [{ size: "S", qty: 0 }] }, 1)).toBe("quantity_required");
    expect(stepErrorKey(goodDraft(), 1)).toBeNull();
  });

  it("nothing reaches the review step without being saveable", () => {
    // اللي بيوصل للمراجعة لازم يعدّي validateIntake كامل، مش فحص الخطوة بس.
    const draft = goodDraft();
    expect(stepErrorKey(draft, 0)).toBeNull();
    expect(stepErrorKey(draft, 1)).toBeNull();
    expect(validateIntake(draft).ok).toBe(true);
  });
});

describe("which form the add button opens", () => {
  it("sends a phone to the quick intake and a desktop to the full form", () => {
    expect(newProductHref(true)).toBe("/products/intake");
    expect(newProductHref(false)).toBe("/cashier/products/new");
  });
});
