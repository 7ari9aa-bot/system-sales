import { describe, expect, it } from "vitest";
import { cashierNavItems, isNavItemActive, navGroups, pageTitle, toCashierNav } from "./navItems";

/** كل مسار في السايدبار، الأب والأبناء، مرة واحدة. */
function allItems() {
  return navGroups.flatMap((group) =>
    group.items.flatMap((item) => [item, ...(item.children ?? [])]),
  );
}

describe("the cashier sidebar", () => {
  it("never points two entries at the same page", () => {
    const paths = allItems().map((item) => item.to);
    expect(new Set(paths).size).toBe(paths.length);
  });

  it("gives every entry a label and an icon", () => {
    for (const item of allItems()) {
      expect(item.label?.trim().length ?? 0).toBeGreaterThan(0);
      expect(item.icon).toBeTruthy();
    }
  });

  it("keeps every child under its parent's path", () => {
    for (const item of navGroups.flatMap((group) => group.items)) {
      for (const child of item.children ?? []) {
        expect(child.to.startsWith(`${item.to}/`)).toBe(true);
      }
    }
  });

  it("has one entry per page, not one page holding several", () => {
    const stock = navGroups.flatMap((g) => g.items).find((i) => i.to === "/inventory");
    expect(stock?.children).toHaveLength(6);
    expect(new Set(stock.children.map((c) => c.to)).size).toBe(6);
  });

  it("names the page you are on", () => {
    expect(pageTitle("/inventory/stocktake")).toBe("الجرد الفعلي");
    expect(pageTitle("/inventory/movements")).toBe("حركة الأصناف");
    expect(pageTitle("/inventory/warehouses")).toBe("الفروع والمخازن");
    expect(pageTitle("/inventory/transfers")).toBe("تحويلات الفروع");
    expect(pageTitle("/inventory/replenishment")).toBe("إعادة التموين");
    expect(pageTitle("/pos")).toBe("الكاشير");
  });

  it("keeps the flat list in step with the groups", () => {
    expect(cashierNavItems).toHaveLength(navGroups.reduce((n, g) => n + g.items.length, 0));
  });

  it("carries the child routes through the sidebar mapping", () => {
    // العيب اللي اتصاد هنا: السايدبار كان بيعيد بناء البنود فيضيّع children.
    const nav = toCashierNav();
    const stock = nav.flatMap((g) => g.items).find((i) => i.to === "/cashier/inventory");
    expect(stock.children.map((c) => c.to)).toEqual([
      "/cashier/inventory/movements",
      "/cashier/inventory/stocktake",
      "/cashier/inventory/import",
      "/cashier/inventory/warehouses",
      "/cashier/inventory/transfers",
      "/cashier/inventory/replenishment",
    ]);
    expect(nav.flatMap((g) => g.items).every((i) => i.to.startsWith("/cashier/"))).toBe(true);
  });

  it("activates only the specific child or item without activating siblings with shared prefixes", () => {
    const productsItem = { to: "/cashier/products", label: "المنتجات" };
    const newProductItem = { to: "/cashier/products/new", label: "إضافة منتج" };
    const allItems = [productsItem, newProductItem];

    // وعند فتح صفحة إضافة منتج، يجب تفعيل «إضافة منتج» فقط وعدم تفعيل «المنتجات»
    expect(isNavItemActive(newProductItem, "/cashier/products/new", allItems)).toBe(true);
    expect(isNavItemActive(productsItem, "/cashier/products/new", allItems)).toBe(false);

    // وعند فتح صفحة المنتجات الرئيسية، يجب تفعيل «المنتجات» فقط
    expect(isNavItemActive(productsItem, "/cashier/products", allItems)).toBe(true);
    expect(isNavItemActive(newProductItem, "/cashier/products", allItems)).toBe(false);

    // وعند تعديل منتج لا يوجد له بند مستقل في السايدبار، يعود لصفحة المنتجات
    expect(isNavItemActive(productsItem, "/cashier/products/p1/edit", allItems)).toBe(true);
    expect(isNavItemActive(newProductItem, "/cashier/products/p1/edit", allItems)).toBe(false);
  });

  it("keeps the operations log out of the main sidebar (Reports/Settings doors)", () => {
    const all = navGroups.flatMap((g) => g.items.flatMap((i) => [i, ...(i.children || [])]));
    expect(all.some((i) => i.to === "/activity-log")).toBe(false);
    expect(all.some((i) => i.to === "/reports")).toBe(true);
  });
});
