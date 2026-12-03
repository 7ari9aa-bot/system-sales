/**
 * لوحة تعديل السعر/الرصيد هي أول مكان في الكاشير بيقرا صلاحية المستخدم فعليًا.
 *
 * الاختبار القديم كان بيحرس الكود المصدري بس (إن السطر موجود). ده بيرسم اللوحة نفسها ويشوف
 * الحقول: موظف بـ`staff` (بلا `inventory:write`) → الحقول والحفظ معطّلين وسبب مكتوب؛ صاحب المحل
 * → شغالين؛ وصلاحية لسه بتحمّل → شغالين والسيرفر هو الحكم (الجاهل مش رفض).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/cashier/api/catalogApi", () => ({
  catalogApi: { setVariantPrice: vi.fn(), moveStock: vi.fn() },
}));
vi.mock("@/cashier/api/useCatalogWrite", () => ({ defaultWarehouseId: vi.fn(async () => "w-1") }));
vi.mock("@/cashier/api/usePosSale", () => ({ CATALOG_KEY: ["catalog"] }));
vi.mock("@/cashier/api/useStock", () => ({ STOCK_KEY: ["stock"] }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

import QuickEditPanel from "./QuickEditPanel";

const PRODUCT = {
  id: "p-1",
  name: "بنطلون جينز",
  variants: [
    { id: "v-1", color: "أسود", size: "M", sellPrice: 200, stock: 3, sku: "S1" },
    { id: "v-2", color: "أزرق", size: "L", sellPrice: 210, stock: 1, sku: "S2" },
  ],
};

const grant = (...codes) => ({ roleCode: "staff", permissions: new Set(codes) });

function draw(access) {
  const qc = new QueryClient();
  return renderToStaticMarkup(
    <QueryClientProvider client={qc}>
      <QuickEditPanel product={PRODUCT} access={access} />
    </QueryClientProvider>
  );
}

const lockedInputs = (html) => (html.match(/<input[^>]*disabled=""/g) ?? []).length;
const lockedButtons = (html) => (html.match(/<button[^>]*disabled=""/g) ?? []).length;

describe("who may edit price and stock from the stock screen", () => {
  it("renders a staff member's numbers but locks both inputs and the save button", () => {
    const html = draw(grant("inventory:read"));
    expect(lockedInputs(html)).toBe(PRODUCT.variants.length * 2); // سعر ورصيد كل مقاس
    expect(lockedButtons(html)).toBe(1); // زرار الحفظ
    expect(html).toContain('data-testid="quick-edit-readonly"');
    expect(html).toContain("inventory:write");
  });

  it("keeps the same panel fully usable for a member who holds the grant", () => {
    const html = draw(grant("inventory:read", "inventory:write"));
    expect(lockedInputs(html)).toBe(0);
    expect(lockedButtons(html)).toBe(0);
    expect(html).not.toContain('data-testid="quick-edit-readonly"');
  });

  it("does not lock the screen while the grant is still loading", () => {
    const html = draw(null);
    expect(lockedInputs(html)).toBe(0);
    expect(lockedButtons(html)).toBe(0);
    expect(html).not.toContain('data-testid="quick-edit-readonly"');
  });
});
