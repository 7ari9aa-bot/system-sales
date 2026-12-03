/**
 * حد إعادة الطلب كان بيتكتب من أي موظف، والخادم بيرفض بـ403.
 *
 * `PUT /stock/{variant}/reorder-level` و`PUT /stock/products/{id}/reorder-level` الاتنين
 * محتاجين `inventory:write` (`pos/router.py:1347,1360`). الخلية بتظهر في شاشة المخزون
 * وفي تفاصيل المنتج، فموظف قراءة كان بيكتب الرقم ويضغط Enter ويشوف «هذا التعديل للمدير
 * أو المالك فقط» بعد ما الرقم اتكتب. الحقل لازم يقفل قبل الكتابة، والسيرفر يفضل الحكم.
 */
import { readFileSync } from "node:fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/cashier/api/useStock", () => ({
  useSetReorderLevel: () => ({ mutate: vi.fn(), isPending: false }),
  useSetProductReorderLevel: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

import ModelReorderLevel from "./ModelReorderLevel";
import ReorderLevelCell from "./ReorderLevelCell";

const grant = (...codes) => ({ roleCode: "staff", permissions: new Set(codes) });

function draw(node) {
  const qc = new QueryClient();
  return renderToStaticMarkup(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
}

const disabled = (html) => (html.match(/disabled=""/g) ?? []).length;

describe("reorder level, per size", () => {
  it("locks the cell for a member without inventory:write and says why", () => {
    const html = draw(<ReorderLevelCell variantId="v-1" value={5} access={grant("inventory:read")} />);
    expect(disabled(html)).toBe(1);
    expect(html).toContain("inventory:write");
  });

  it("leaves the cell open for a member who holds inventory:write", () => {
    const html = draw(
      <ReorderLevelCell variantId="v-1" value={5} access={grant("inventory:read", "inventory:write")} />
    );
    expect(disabled(html)).toBe(0);
    expect(html).not.toContain("محتاج صلاحية");
  });

  it("does not lock the cell while the grant is still unknown", () => {
    const html = draw(<ReorderLevelCell variantId="v-1" value={5} access={null} />);
    expect(disabled(html)).toBe(0);
  });
});

describe("reorder level, whole model", () => {
  it("locks the field and the apply button without inventory:write", () => {
    const html = draw(<ModelReorderLevel productId="p-1" sizes={4} access={grant("inventory:read")} />);
    // حقل + زرار التطبيق
    expect(disabled(html)).toBe(2);
    expect(html).toContain("inventory:write");
  });

  it("leaves both usable with the grant", () => {
    const html = draw(
      <ModelReorderLevel productId="p-1" sizes={4} access={grant("inventory:read", "inventory:write")} />
    );
    // الزرار لسه معطّل لأن النص فاضي، وده شرط الشكل مش شرط الصلاحية
    expect(disabled(html)).toBe(1);
    expect(html).not.toContain("محتاج صلاحية");
  });
});

describe("the guard sits in front of the request, not only on the control", () => {
  const src = (rel) =>
    readFileSync(new URL(`../../../${rel}`, import.meta.url), "utf8");

  it("per-size cell reverts and returns before it calls the API", () => {
    const code = src("cashier/components/inventory/ReorderLevelCell.jsx");
    const guard = code.indexOf("if (!canWrite) {");
    expect(guard).toBeGreaterThan(-1);
    expect(guard).toBeLessThan(code.indexOf("save.mutate("));
    expect(code).toMatch(/setText\(String\(value\)\)/);
  });

  it("model apply button is wired to the grant, not only to a filled field", () => {
    // النص فاضي في الرسم، فالزرار معطّل في الحالتين — الشرط لازم يتأكد من مصدره
    const code = src("cashier/components/inventory/ModelReorderLevel.jsx");
    expect(code).toMatch(/disabled=\{save\.isPending \|\| !canWrite \|\| !String\(text\)\.trim\(\)\}/);
  });

  it("model field returns before it calls the API", () => {
    const code = src("cashier/components/inventory/ModelReorderLevel.jsx");
    const guard = code.indexOf("if (!canWrite) return;");
    expect(guard).toBeGreaterThan(-1);
    expect(guard).toBeLessThan(code.indexOf("save.mutate("));
  });
});
