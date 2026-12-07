import { describe, expect, it } from "vitest";
import { dedupeCategories } from "./categoryList";

// The apparel starter tree plants one leaf per branch, so the raw list holds
// "أحذية" three times (رجالي/نسائي/أطفال), "بناطيل" twice and "ملابس داخلية"
// twice. The same name under another parent is a different shelf (the
// backend guard is (tenant, parent, name)), so the list collapses only
// same-name rows under the SAME parent — and every entry carries its parent
// path as `label`, so a dropdown can tell the siblings apart.
describe("dedupeCategories", () => {
  const tree = [
    { id: "m", name: "رجالي", parent_id: null },
    { id: "w", name: "نسائي", parent_id: null },
    { id: "k", name: "أطفال", parent_id: null },
    { id: "m-shoes", name: "أحذية", parent_id: "m" },
    { id: "m-pants", name: "بناطيل", parent_id: "m" },
    { id: "w-shoes", name: "أحذية", parent_id: "w" },
    { id: "w-pants", name: "بناطيل", parent_id: "w" },
    { id: "w-under", name: "ملابس داخلية", parent_id: "w" },
    { id: "m-under", name: "ملابس داخلية", parent_id: "m" },
    { id: "k-shoes", name: "أحذية", parent_id: "k" },
  ];

  it("shows each parent / child once, in first-seen order", () => {
    expect(dedupeCategories(tree).map((c) => [c.id, c.label])).toEqual([
      ["m", "رجالي"],
      ["w", "نسائي"],
      ["k", "أطفال"],
      ["m-shoes", "رجالي / أحذية"],
      ["m-pants", "رجالي / بناطيل"],
      ["w-shoes", "نسائي / أحذية"],
      ["w-pants", "نسائي / بناطيل"],
      ["w-under", "نسائي / ملابس داخلية"],
      ["m-under", "رجالي / ملابس داخلية"],
      ["k-shoes", "أطفال / أحذية"],
    ]);
  });

  it("collapses true duplicates under the same parent, keeping every id", () => {
    const rows = dedupeCategories([
      { id: "m", name: "رجالي", parent_id: null },
      { id: "w", name: "نسائي", parent_id: null },
      { id: "a", name: "أحذية", parent_id: "m" },
      { id: "b", name: "أحذية", parent_id: "m" },
      { id: "c", name: "أحذية", parent_id: "w" },
    ]);
    expect(rows.map((c) => c.label)).toEqual([
      "رجالي",
      "نسائي",
      "رجالي / أحذية",
      "نسائي / أحذية",
    ]);
    expect(rows[2].ids).toEqual(["a", "b"]);
  });

  it("keeps the old collapse when no parent is given at all", () => {
    const rows = dedupeCategories([
      { id: "m-shoes", name: "أحذية" },
      { id: "w-shoes", name: "أحذية" },
      { id: "k-shoes", name: "أحذية" },
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0].ids).toEqual(["m-shoes", "w-shoes", "k-shoes"]);
    expect(rows[0].label).toBe("أحذية");
  });

  it("leaves a list with no duplicates untouched, and skips blank names", () => {
    expect(dedupeCategories([{ id: "a", name: "قمصان" }])).toEqual([
      { id: "a", name: "قمصان", parent_id: null, label: "قمصان", ids: ["a"] },
    ]);
    expect(dedupeCategories([{ id: "a", name: "  " }, { id: "b", name: "قمصان" }]).map((c) => c.name)).toEqual(["قمصان"]);
    expect(dedupeCategories([])).toEqual([]);
    expect(dedupeCategories(null)).toEqual([]);
  });
});
