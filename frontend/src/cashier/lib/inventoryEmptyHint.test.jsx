/**
 * شاشة المخزون كانت بتقول «لا توجد نتائج تطابق كلمات البحث» لما تختار موسمًا
 * ومفيش ولا منتج مسجّل عليه موسم — الرسالة بتضلّع المالك عن السبب الحقيقي.
 * الحارس ده بيثبت إن السبب بيتقال صريح، وإن الجدول بيعرضه، وإن الشاشة بتوصّله.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { inventoryEmptyHint } from "./inventoryEmptyHint";

const FRONTEND = new URL("../../../", import.meta.url);
const read = (rel) => readFileSync(new URL(`src/${rel}`, FRONTEND), "utf8");

describe("inventoryEmptyHint", () => {
  it("يقول إن الموسم مش مسجّل على المنتجات لما الفلتر موسم والنتيجة فاضية", () => {
    const hint = inventoryEmptyHint({ filters: { season: "FW26" }, rows: [] });
    expect(hint).toContain("FW26");
    expect(hint).toContain("صفحة المنتج");
  });

  it("مايتكلمش لما فيه نتائج", () => {
    expect(inventoryEmptyHint({ filters: { season: "FW26" }, rows: [{ id: "1" }] })).toBe("");
  });

  it("مايتكلمش لما الفلتر مش موسم", () => {
    expect(inventoryEmptyHint({ filters: { season: "   " }, rows: [] })).toBe("");
    expect(inventoryEmptyHint({ filters: {}, rows: [] })).toBe("");
    expect(inventoryEmptyHint({ rows: [] })).toBe("");
  });

  it("بيتجاهل المسافات حوالين اسم الموسم", () => {
    expect(inventoryEmptyHint({ filters: { season: "  SS26  " }, rows: [] })).toContain("«SS26»");
  });
});

describe("wiring", () => {
  it("الجدول بيعرض السبب اللي جاي من الشاشة بدل الرسالة العامة", () => {
    const table = read("cashier/components/inventory/SizeMatrixTable.jsx");
    expect(table).toMatch(/emptyHint/);
    expect(table).toMatch(/emptyHint\s*\?/);
  });

  it("شاشة المخزون بتحسب السبب من الفلاتر وتبعته للجدول", () => {
    const screen = read("cashier/routes/_authed/inventory.index.jsx");
    expect(screen).toMatch(/inventoryEmptyHint/);
    expect(screen).toMatch(/emptyHint=\{/);
  });
});
