import { describe, expect, it } from "vitest";
import { dedupeCategories } from "./categoryList";

// The apparel starter tree plants one leaf per branch, so the raw list holds
// "أحذية" three times (رجالي/نسائي/أطفال), "بناطيل" twice and "ملابس داخلية"
// twice — and every dropdown that reads the flat list shows each name that
// many times. The list itself collapses same-name rows to the first one.
describe("dedupeCategories", () => {
  const tree = [
    { id: "m-shoes", name: "أحذية" },
    { id: "m-pants", name: "بناطيل" },
    { id: "w-shoes", name: "أحذية" },
    { id: "w-pants", name: "بناطيل" },
    { id: "w-under", name: "ملابس داخلية" },
    { id: "m-under", name: "ملابس داخلية" },
    { id: "k-shoes", name: "أحذية" },
  ];

  it("shows each name once, in first-seen order, keeping the first id", () => {
    expect(dedupeCategories(tree).map((c) => [c.id, c.name])).toEqual([
      ["m-shoes", "أحذية"],
      ["m-pants", "بناطيل"],
      ["w-under", "ملابس داخلية"],
    ]);
  });

  it("keeps every merged id, so products filed under a sibling row still resolve", () => {
    const [shoes, pants, under] = dedupeCategories(tree);
    expect(shoes.ids).toEqual(["m-shoes", "w-shoes", "k-shoes"]);
    expect(pants.ids).toEqual(["m-pants", "w-pants"]);
    expect(under.ids).toEqual(["w-under", "m-under"]);
  });

  it("leaves a list with no duplicates untouched, and skips blank names", () => {
    expect(dedupeCategories([{ id: "a", name: "قمصان" }])).toEqual([{ id: "a", name: "قمصان", ids: ["a"] }]);
    expect(dedupeCategories([{ id: "a", name: "  " }, { id: "b", name: "قمصان" }]).map((c) => c.name)).toEqual(["قمصان"]);
    expect(dedupeCategories([])).toEqual([]);
    expect(dedupeCategories(null)).toEqual([]);
  });
});
