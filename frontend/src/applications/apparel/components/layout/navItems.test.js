import { describe, expect, it } from "vitest";
import { cashierNavItems, navGroups, pageTitle, toCashierNav } from "./navItems";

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

  it("offers no supply-chain console, because apparel does not run one", () => {
    // سلاسل الإمداد خرجت من تطبيق الملابس (docs/FUNDAMENTALS.md §1): استلام وجودة وتحويلات
    // ومحرك تجديد ومواقع رفوف وتقييم FIFO وتتبع دفعات وتخصيص قنوات — ولا واحدة منهم شغل
    // محل ملابس. البند وأبناؤه السبعة اتشالوا، وصفحاتهم اتمسحت معاهم.
    const items = allItems().map((item) => item.to);
    expect(items.filter((to) => to.startsWith("/supply-chain"))).toEqual([]);
    expect(items).toContain("/inventory");
    expect(items).toContain("/inventory/movements");
  });

  it("names the page you are on", () => {
    expect(pageTitle("/inventory/stocktake")).toBe("الجرد الفعلي");
    expect(pageTitle("/pos")).toBe("الكاشير");
    // A bookmark to the removed console reads as inventory, not as a titled empty screen.
    expect(pageTitle("/cashier/supply-chain/receipts")).toBe("المخزون");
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
    ]);
    expect(nav.flatMap((g) => g.items).every((i) => i.to.startsWith("/cashier/"))).toBe(true);
  });
});
