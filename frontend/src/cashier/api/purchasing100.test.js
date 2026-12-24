import { describe, expect, it } from "vitest";
import {
  addDaysIso, agingFromApi, barcodeLabelsFromApi, buildPayment,
  buildPurchaseOrder, buildPurchaseOrderEdit, editLine, orderFromApi,
  parseSerialLines, purchaseDocumentText,
  summaryFromApi, vatPreview,
} from "./purchasingAdapter";
import { URGENT_KINDS } from "@/lib/notificationSounds";
import { mayPurchase } from "@/cashier/lib/usePermissions";

const base = {
  warehouseId: "w1", date: "2026-12-23",
  lines: [{ variantId: "v1", label: "قميص", qty: 2, unitCost: "100.00", total: "200.00" }],
};

describe("purchases 100% payload", () => {
  it("plain receiving keeps the old payload (no spec fields invented)", () => {
    const r = buildPurchaseOrder({ ...base, receiveNow: true });
    expect(r.ok).toBe(true);
    expect(Object.keys(r.payload).sort()).toEqual(["lines", "order_date", "receive_now", "warehouse_id"]);
  });
  it("supplier invoice ref, VAT and terms/due travel when filled; due derives from terms", () => {
    const r = buildPurchaseOrder({
      ...base, supplierId: "s1", supplierInvoiceRef: "INV-9", supplierInvoiceDate: "2026-12-22",
      vatRate: "14", paymentTermsDays: "30",
    });
    expect(r.payload).toMatchObject({
      supplier_invoice_ref: "INV-9", supplier_invoice_date: "2026-12-22",
      vat_rate: "14", payment_terms_days: 30,
    });
    // Derived due is omitted: server bases it on the invoice date (12-22+30).
    expect(r.payload).not.toHaveProperty("due_date");
  });
  it("inline new model groups variants with selling price; existing lines stay plain", () => {
    const r = buildPurchaseOrder({
      ...base,
      lines: [
        ...base.lines,
        { variantId: "new:فستان:أسود:M", label: "فستان · أسود · M", qty: 3, unitCost: "200.00", total: "600.00",
          newModel: { name: "فستان", sellingPrice: "450.00" }, color: "أسود", size: "M", sellingPrice: "450.00" },
      ],
    });
    expect(r.ok).toBe(true);
    expect(r.payload.lines).toEqual([{ variant_id: "v1", quantity: "2", unit_cost: "100.00" }]);
    // Backend NewModelIn shape: title + option_values + per-variant price.
    expect(r.payload.new_models).toEqual([{
      title: "فستان",
      variants: [{ option_values: { color: "أسود", size: "M" }, quantity: "3", unit_cost: "200.00", selling_price: "450.00" }],
    }]);
  });
  it("new model without selling price is refused", () => {
    const r = buildPurchaseOrder({ ...base, lines: [
      { variantId: "new:x::M", label: "x", qty: 1, unitCost: "10.00", total: "10.00",
        newModel: { name: "x" }, color: "", size: "M" }] });
    expect(r.ok).toBe(false);
  });
  it("editLine changes qty and cost in place", () => {
    const r = editLine(base.lines, "v1", { qty: "5", unitCost: "90.00" });
    expect(r.lines[0]).toMatchObject({ qty: 5, unitCost: "90.00", total: "450.00" });
    expect(editLine(base.lines, "v1", { qty: "0" }).ok).toBe(false);
  });
  it("vatPreview is exact cents", () => {
    expect(vatPreview("200.00", "14")).toBe("28.00");
    expect(vatPreview("99.99", "14")).toBe("14.00");
    expect(vatPreview("200.00", "")).toBe("0.00");
  });
  it("cheque payment requires and carries its due date", () => {
    expect(buildPayment({ supplierId: "s1", amount: "50", method: "cheque" }).ok).toBe(false);
    const r = buildPayment({ supplierId: "s1", amount: "50", method: "cheque", chequeDueDate: "2027-02-01" });
    expect(r.payload).toMatchObject({ method: "cheque", cheque_due_date: "2027-02-01" });
  });
});

describe("mapping + aging + alerts + handoff", () => {
  const order = orderFromApi({
    id: "o1", number: "PO-1", order_date: "2026-12-01", supplier_id: "s1", warehouse_id: "w1",
    status: "partially_received", payment_status: "partial", total: "1000.00", paid: "400.00", balance: "600.00",
    supplier_invoice_ref: "INV-9", vat_rate: "14", vat_amount: "140.00", due_date: "2026-12-10",
    lines: [{ id: "l1", variant_id: "v1", product_id: "p1", product_name: "قميص", color: "أسود", size: "M",
      quantity: 10, quantity_received: 4, quantity_closed_short: 1, unit_cost: "100.00", line_total: "1000.00",
      sku: "SKU1", barcode: "622123", selling_price: "250.00" }],
  }, { suppliers: { s1: "النيل" } });

  it("maps spec fields and closed-short remaining", () => {
    expect(order).toMatchObject({ supplierInvoiceRef: "INV-9", vatAmount: "140.00", dueDate: "2026-12-10" });
    expect(order.items[0]).toMatchObject({ remaining: 5, quantityClosedShort: 1, barcode: "622123", sellingPrice: "250.00" });
  });
  it("document text carries lines and total for preview/WhatsApp", () => {
    const text = purchaseDocumentText(order, { supplierPhone: "0100" });
    expect(text).toContain("PO-1");
    expect(text).toContain("1000.00");
  });
  it("addDaysIso crosses months", () => {
    expect(addDaysIso("2026-12-23", 30)).toBe("2027-01-22");
  });
});

describe("permission separation read/write/pay", () => {
  const access = (codes) => ({ permissions: new Set(codes) });
  it("unknown access stays permissive; server decides", () => {
    expect(mayPurchase(null, "pay")).toBe(true);
    expect(mayPurchase({ unknown: true }, "write")).toBe(true);
  });
  it("mirrors the server: inventory:write writes/reads but does NOT pay", () => {
    expect(mayPurchase(access(["inventory:write"]), "write")).toBe(true);
    expect(mayPurchase(access(["inventory:write"]), "read")).toBe(true);
    expect(mayPurchase(access(["inventory:write"]), "pay")).toBe(false);
  });
  it("purchasing:pay pays alone; purchasing:read only reads", () => {
    expect(mayPurchase(access(["purchasing:pay"]), "pay")).toBe(true);
    expect(mayPurchase(access(["purchasing:pay"]), "write")).toBe(false);
    expect(mayPurchase(access(["purchasing:pay"]), "read")).toBe(false);
    expect(mayPurchase(access(["purchasing:read"]), "read")).toBe(true);
    expect(mayPurchase(access(["purchasing:read"]), "write")).toBe(false);
    expect(mayPurchase(access(["purchasing:read"]), "pay")).toBe(false);
  });
});

describe("adversarial blockers (adapter)", () => {
  const form = {
    warehouseId: "w1", date: "2026-12-23",
    lines: [{ variantId: "v1", label: "قميص", qty: 2, unitCost: "100.00", total: "200.00" }],
  };
  const initial = { vatRate: "14", vatAmount: "28.00", vatIncluded: false };

  it("draft edit sends explicit nulls for cleared fields", () => {
    const r = buildPurchaseOrderEdit(
      { ...form, supplierId: "", supplierName: "", note: "", supplierInvoiceRef: "",
        supplierInvoiceDate: "", discountAmount: "", freightAmount: "",
        paymentTermsDays: "", expectedAt: "", dueDate: "",
        vatRate: "14", vatAmount: "28.00", vatIncluded: false },
      initial,
    );
    expect(r.ok).toBe(true);
    for (const key of ["supplier_id", "supplier_name", "note", "supplier_invoice_ref",
      "supplier_invoice_date", "discount_amount", "freight_amount",
      "payment_terms_days", "expected_at", "due_date"]) {
      expect(r.payload[key]).toBeNull();
    }
    expect(r.payload).not.toHaveProperty("receive_now");
  });

  it("VAT unchanged is omitted (server freezes); cleared sends nulls; rate change re-derives", () => {
    const frozen = buildPurchaseOrderEdit(
      { ...form, vatRate: "14", vatAmount: "28.00", vatIncluded: false }, initial);
    expect(frozen.payload).not.toHaveProperty("vat_rate");
    expect(frozen.payload).not.toHaveProperty("vat_amount");
    const cleared = buildPurchaseOrderEdit(
      { ...form, vatRate: "", vatAmount: "", vatIncluded: false }, initial);
    expect(cleared.payload.vat_rate).toBeNull();
    expect(cleared.payload.vat_amount).toBeNull();
    const rederived = buildPurchaseOrderEdit(
      { ...form, vatRate: "10", vatAmount: "28.00", vatIncluded: false }, initial);
    expect(rederived.payload.vat_rate).toBe("10");
    expect(rederived.payload.vat_amount).toBeNull();
  });

  it("payment carries reference/paid_on and refuses inactive, future, past cheque, over-balance", () => {
    const ok = buildPayment(
      { supplierId: "s1", supplierStatus: "active", amount: "50.00", method: "cheque",
        paidOn: "2026-12-20", chequeDueDate: "2026-12-25", reference: "CHQ-9" },
      { owed: "100.00", todayIso: "2026-12-24" },
    );
    expect(ok.ok).toBe(true);
    expect(ok.payload).toMatchObject({ paid_on: "2026-12-20", reference: "CHQ-9" });
    expect(buildPayment(
      { supplierId: "s1", supplierStatus: "inactive", amount: "5", method: "cash" },
      { owed: "100.00" }).ok).toBe(false);
    expect(buildPayment(
      { supplierId: "s1", amount: "5", method: "cash", paidOn: "2026-12-25" },
      { owed: "100.00", todayIso: "2026-12-24" }).ok).toBe(false);
    expect(buildPayment(
      { supplierId: "s1", amount: "5", method: "cheque", paidOn: "2026-12-20", chequeDueDate: "2026-12-19" },
      { owed: "100.00", todayIso: "2026-12-24" }).ok).toBe(false);
    expect(buildPayment(
      { supplierId: "s1", amount: "100.01", method: "cash" }, { owed: "100.00" }).ok).toBe(false);
  });

  it("summary/aging/barcode mappers keep server figures", () => {
    const summary = summaryFromApi({
      invoices_total: 3, open_payable: "600.00", total_received: "1000.00",
      paid: "400.00", credit_returns: "0.00", balance: "600.00",
      supplier_credit: "0.00", unpaid_count: 1, pieces_received: 10,
    });
    expect(summary.openPayable).toBe("600.00");
    expect(summary.totalReceived).toBe("1000.00");
    const aging = agingFromApi({
      totals: { current: "0.00", days_1_30: "600.00", total: "600.00", unallocated: "0.00" },
      suppliers: [{ documents: [{
        purchase_order_id: "o1", number: "PO-1", supplier_id: "s1", balance: "600.00",
        bucket: "days_1_30", days_overdue: 5, due_date: "2026-12-19",
      }] }],
    });
    expect(aging.d1_30).toMatchObject({ count: 1, amount: "600.00" });
    expect(aging.total).toBe("600.00");
    const labels = barcodeLabelsFromApi([
      { variant_id: "v1", product_name: "قميص", copies: 6, barcode: "123", needs_barcode: false },
      { variant_id: "v2", product_name: "قميص", copies: 0, barcode: "124" },
      { variant_id: "v3", product_name: "بنطلون", copies: 2, barcode: null, sku: "SKU-3", needs_barcode: true },
    ]);
    expect(labels).toHaveLength(2);
    expect(labels[1]).toMatchObject({ qty: 2, barcode: "", needsBarcode: true });
  });

  it("serial parse refuses truncation and missing variants", () => {
    const variantsByColorSize = { "أسود__M": { id: "v1" }, "أسود__L": { id: "v2" } };
    const bad = parseSerialLines({
      variantsByColorSize, colors: ["أسود"], sizes: ["M", "L"],
      curveCounts: { M: "2.5", L: "1" }, packCount: "2", unitCost: "50.00",
    });
    expect(bad.ok).toBe(false);
    const missing = parseSerialLines({
      variantsByColorSize, colors: ["أبيض"], sizes: ["M"],
      curveCounts: { M: "1" }, packCount: "1", unitCost: "50.00",
    });
    expect(missing.ok).toBe(false);
    const good = parseSerialLines({
      variantsByColorSize, colors: ["أسود"], sizes: ["M", "L"],
      curveCounts: { M: "2", L: "0" }, packCount: "3", unitCost: "50.00",
    });
    expect(good.ok).toBe(true);
    expect(good.totalPieces).toBe(6);
  });

  it("vat preview honours discount and included extraction; overdue is urgent", () => {
    expect(vatPreview("1000.00", "14", { discountAmount: "100.00" })).toBe("126.00");
    expect(vatPreview("114.00", "14", { vatIncluded: true })).toBe("14.00");
    expect(URGENT_KINDS).toContain("supplier_payment_overdue");
    expect(URGENT_KINDS).not.toContain("supplier_payment_due_soon");
    expect(URGENT_KINDS).not.toContain("purchase_partial_pending");
  });
});
