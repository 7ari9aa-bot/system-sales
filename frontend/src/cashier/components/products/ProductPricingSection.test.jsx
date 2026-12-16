import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ProductPricingSection from "./ProductPricingSection";

describe("ProductPricingSection: light definition, optional opening balance", () => {
  it("renders a dedicated field for total pieces / quantity", () => {
    const form = { sellPrice: "250", unitCost: "150", threshold: "5", totalQuantity: "100" };
    const html = renderToStaticMarkup(
      <ProductPricingSection form={form} onPatch={() => {}} rowsCount={0} />
    );
    expect(html).toContain("رصيد افتتاحي (اختياري — صفر مسموح)");
    expect(html).toContain("اتركها صفرًا واحفظ المنتج تعريفًا فقط");
    expect(html).toContain('value="100"');
    expect(html).toContain("سعر البيع (ج.م)");
    expect(html).toContain("سعر شراء القطعة (ج.م)");
  });

  it("shows distribution helper button when variants exist and quantity is positive", () => {
    const form = { sellPrice: "250", unitCost: "150", threshold: "5", totalQuantity: "100" };
    const html = renderToStaticMarkup(
      <ProductPricingSection
        form={form}
        onPatch={() => {}}
        rowsCount={4}
        onDistributeQuantity={() => {}}
      />
    );
    expect(html).toContain("توزيع الـ 100 قطعة بالتساوي على 4 تركيبة");
  });
  it("edit mode: quantity is the real stock, read-only, no silent distribute", () => {
    const form = { sellPrice: "250", unitCost: "150", threshold: "5", totalQuantity: "100" };
    const html = renderToStaticMarkup(
      <ProductPricingSection form={form} onPatch={() => {}} rowsCount={4} onDistributeQuantity={() => {}} quantityReadOnly />
    );
    // No duplicate total field in edit: summary + matrix already show it.
    expect(html).not.toContain('value="100"');
    expect(html).toContain("ملخص المخزون");
    expect(html).not.toContain("الأسعار والرصيد الافتتاحي");
    expect(html).not.toContain("توزيع الـ");
    expect(html).toContain("/cashier/inventory");
  });
});
