import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import ChannelsSection from "./ChannelsSection";

const assistant = {
  id: "a1",
  kind: "sales_intelligence",
  name: "مساعد المتجر",
  version: 3,
  channels: ["whatsapp"],
  allowed_tools: ["si_metric", "si_shop", "si_finance"],
};
const reply = {
  ...assistant,
  id: "a2",
  kind: "customer",
  name: "وكيل الرد",
  allowed_tools: ["search_catalog", "get_my_orders", "handover_to_human"],
};

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <ChannelsSection agent={assistant} canSave onSave={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("channels section", () => {
  it("hides the reply-channel toggles on the store-assistant tab and says why (H5)", () => {
    const out = html();
    expect(out).toContain("لا يرد على أي قناة");
    expect(out).not.toContain("واتساب");
    // Its tools stay visible — reading store data is the assistant's job.
    expect(out).toContain("قراءة مؤشرات المبيعات");
  });

  it("shows the reply-channel toggles on the reply-agent tab (H5)", () => {
    const out = html({ agent: reply });
    expect(out).toContain("واتساب");
    expect(out).toContain("تيليغرام");
  });

  it("shows tool names as Arabic labels, never raw snake_case (H7)", () => {
    const out = html({ agent: reply });
    expect(out).toContain("البحث في كتالوج المنتجات");
    expect(out).toContain("قراءة فاتورة العميل");
    expect(out).toContain("التسليم إلى موظف");
    expect(out).not.toContain("search_catalog");
    expect(out).not.toContain("get_my_orders");
    expect(out).not.toContain("handover_to_human");
  });

  it("shows the store-assistant tools in Arabic too (H7)", () => {
    const out = html();
    expect(out).toContain("قراءة مؤشرات المبيعات");
    expect(out).toContain("بيانات المحل");
    expect(out).toContain("بيانات المالية");
    expect(out).not.toContain("si_metric");
    expect(out).not.toContain("si_shop");
    expect(out).not.toContain("si_finance");
  });
});

describe("facebook is not silently dropped (audit)", () => {
  it("reply tab shows the five reply chips and names Facebook with the reason it has no toggle", () => {
    const out = html({ agent: { ...reply, channels: [] } });
    for (const label of ["واتساب", "ماسنجر", "إنستجرام", "تيليغرام", "محادثة الموقع"]) {
      expect(out).toContain(label);
    }
    expect(out).toContain('data-testid="agent-facebook-note"');
    expect(out).toContain("فيسبوك");
    expect(out).toContain("مش رسائل خاصة");
  });
});
