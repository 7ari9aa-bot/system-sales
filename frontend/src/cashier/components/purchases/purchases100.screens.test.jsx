// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

vi.mock("@/cashier/components/ui/dialog", () => ({
  Dialog: ({ children }) => <div>{children}</div>,
  DialogContent: ({ children, dir, className }) => <div dir={dir} className={className}>{children}</div>,
  DialogHeader: ({ children }) => <div>{children}</div>,
  DialogTitle: ({ children }) => <h2>{children}</h2>,
  DialogDescription: ({ children }) => <div>{children}</div>,
  DialogFooter: ({ children }) => <div>{children}</div>,
}));

import PurchaseFilters from "./PurchaseFilters";
import PurchaseDetailsDialog from "./PurchaseDetailsDialog";
import PurchaseFormDialog from "./PurchaseFormDialog";
import SupplierHistoryDialog from "@/cashier/components/suppliers/SupplierHistoryDialog";
import SupplierPaymentDialog from "@/cashier/components/suppliers/SupplierPaymentDialog";
import PurchasesPage from "@/cashier/routes/_authed/purchases.jsx";
import { MemoryRouter } from "react-router-dom";

const order = {
  id: "o1", number: "PO-2026-0001", date: "2026-12-01", supplierId: "s1", supplierName: "النيل",
  receipt: "partially_received", payment: "partial", total: "1000.00", paid: "400.00", balance: "600.00",
  pieces: 10, dueDate: "2026-12-10", supplierInvoiceRef: "INV-9", warehouseName: "الرئيسي", note: "",
  items: [{ lineId: "l1", variantId: "v1", name: "قميص", color: "أسود", size: "M", qty: 10,
    quantityReceived: 4, remaining: 6, unitCost: "100.00", total: "1000.00", barcode: "622123" }],
};
const supplier = {
  id: "s1", name: "النيل", company: "نيل تكستايل", phone: "0100", agent: "أحمد", city: "القاهرة",
  address: "", notes: "", status: "active", total: "1000.00", paid: "400.00", credit: "0.00", balance: "600.00",
  paymentTermsDays: 30,
};
const draw = (node, lang = "ar") =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider forceLang={lang}>{node}</I18nProvider>
    </QueryClientProvider>,
  );

describe("purchases 100% screens", () => {
  it("filters are one line with search + supplier + receipt + payment", () => {
    const html = draw(<PurchaseFilters term="" onTerm={() => {}} supplierId="" onSupplier={() => {}}
      receipt="" onReceipt={() => {}} payment="" onPayment={() => {}} onReset={() => {}} suppliers={[supplier]} />);
    expect(html).toContain("بحث برقم الفاتورة");
    expect(html).not.toContain("فلاتر البحث");
  });

  it("entry dialog: mode first, four tabs, supplier/invoice/VAT/terms fields, no 372px cap", () => {
    const html = draw(<PurchaseFormDialog open onOpenChange={() => {}} suppliers={[supplier]} catalog={[]}
      warehouses={[{ id: "w1", name: "الرئيسي", is_active: true }]} onSubmit={() => {}} pending={false} error={null} />);
    for (const text of ["وصلت بضاعة", "طلبت من مورد", "بند بند", "سيريا / دستة", "موديل جديد",
      "رقم فاتورة المورد", "ضريبة %", "أجل الدفع (أيام)", "تاريخ الاستحقاق", "حفظ واستلام البضاعة",
      "البضاعة وصلت المحل، أم ما زالت طلبًا عند المورد؟", "المختار", "تاريخ الاستلام"]) {
      expect(html).toContain(text);
    }
    expect(html).not.toContain("372px");
    expect(html).not.toContain("bg-card");
  });

  it("entry dialog renders English in English mode", () => {
    const html = draw(<PurchaseFormDialog open onOpenChange={() => {}} suppliers={[supplier]} catalog={[]}
      warehouses={[{ id: "w1", name: "Main", is_active: true }]} onSubmit={() => {}} pending={false} error={null} />, "en");
    expect(html).toContain("Goods arrived");
    expect(html).toContain("Supplier invoice no.");
    expect(html).toContain('dir="ltr"');
  });

  it("invoice profile: partial columns merged, close-short + print + barcode actions, supplier link", () => {
    const html = draw(<PurchaseDetailsDialog open onOpenChange={() => {}} order={order}
      onPay={() => {}} onReceive={() => {}} onCancel={() => {}} onSupplier={() => {}}
      onCloseShort={() => {}} onPrintSend={() => {}} onBarcode={() => {}}
      onPartialDraft={() => {}} onPartialConfirm={() => {}} receipts={[]} payments={[]} todayIso="2026-12-23" />);
    for (const text of ["وصل سليم", "وصل تالف", "إقفال على الناقص", "طباعة / إرسال الطلب", "باركود المستلم", "النيل", "INV-9"]) {
      expect(html).toContain(text);
    }
    expect(html).not.toContain("372px");
  });

  it("supplier profile: tabs, partial invoice payable, aging, no empty double tables", () => {
    const html = draw(<SupplierHistoryDialog open onOpenChange={() => {}} supplier={supplier}
      orders={[order]} returns={[]} payments={[]} onPay={() => {}} onInvoice={() => {}} todayIso="2026-12-23" />);
    for (const text of ["فواتير", "مرتجعات", "دفعات", "المستحق بعد المرتجعات", "أعمار المستحق", "دفع"]) {
      expect(html).toContain(text);
    }
    expect(html).not.toContain("372px");
  });

  it("page: compact hero image, summary once, table surface", () => {
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider forceLang="ar">
          <MemoryRouter initialEntries={["/cashier/purchases"]}><PurchasesPage /></MemoryRouter>
        </I18nProvider>
      </QueryClientProvider>,
    );
    expect(html).toContain("المشتريات");
    expect(html).toContain("تسجيل توريد جديد");
    expect(html).toContain("المستحق");
    expect(html).toContain("base44"); // HAMED: page images stay, compact
    expect(html).toContain("min-h-[92px]");
    expect(html).toContain('aria-label="حالة الاستلام"');
    expect(html).toContain('aria-label="حالة الدفع"');
    expect(html).not.toContain("جدول فواتير التوريد");
  });

  it("payment dialog offers postdated cheque", () => {
    const html = draw(<SupplierPaymentDialog open onOpenChange={() => {}} supplier={supplier} order={order}
      onSubmit={() => {}} pending={false} error={null} />);
    expect(html).toContain("دفعة لـ النيل");
    expect(html).toContain("المبلغ");
  });
});
