/* eslint-disable no-undef -- the vitest runner is Node, not the browser bundle */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// حارس المسارات: شاشة المخزون (الموبايل والديسكتوب) بتعدّل المنتج بنفس مسارات الديسكتوب.
// لو حد كتب مسار API جديد جوّه شاشة، أو نادى fetch مباشرة، الاختبار بيفشل — لأن ده معناه
// مسار تاني بيتصرف لوحده ويفلت من الصلاحيات والتحقق اللي في catalogApi.
const read = (p) => readFileSync(resolve(process.cwd(), p), "utf8");

const SCREENS = [
  "src/cashier/components/inventory/QuickEditPanel.jsx",
  "src/cashier/components/inventory/ProductDetailsDialog.jsx",
  "src/cashier/components/inventory/quickEdit.js",
];

describe("the product lifecycle from the stock screen reuses the desktop routes", () => {
  it("never writes an API path of its own", () => {
    for (const file of SCREENS) {
      const src = read(file);
      expect(src, `${file} must not build /api/v1 paths`).not.toMatch(/\/api\/v1/);
      expect(src, `${file} must not call fetch directly`).not.toMatch(/\bfetch\s*\(/);
    }
  });

  it("changes price, stock and archive through catalogApi only", () => {
    const panel = read("src/cashier/components/inventory/QuickEditPanel.jsx");
    expect(panel).toMatch(/catalogApi\.setVariantPrice\(/);
    expect(panel).toMatch(/catalogApi\.moveStock\(/);
    const dialog = read("src/cashier/components/inventory/ProductDetailsDialog.jsx");
    expect(dialog).toMatch(/catalogApi\.archiveProduct\(/);
  });

  it("keeps one implementation: the mobile view renders the same dialog component", () => {
    const route = read("src/cashier/routes/_authed/inventory.index.jsx");
    // الشاشتين (المصفوفة والبطاقات) بيفتحوا نفس الحوار، فمفيش شاشة تعديل تانية للموبايل.
    expect(route.match(/<ProductDetailsDialog/g)).toHaveLength(1);
    expect(route).not.toMatch(/MobileProduct|ProductMobile/);
  });
});
