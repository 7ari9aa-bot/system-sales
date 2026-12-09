import { describe, expect, it } from "vitest";
import { rowFromList, totalsOf } from "./salesLog";
import { statusOf } from "./receiptAdapter";
import { fetchAllReceiptRows, fetchReturnableSales, pageReceipts } from "./usePosSale";
import { settlementSummary } from "./exchangePlan";
import { buildCsv, csvCell } from "@/cashier/lib/exportCsv";
import { setShopCurrency } from "@/cashier/lib/format";

const listRow = (over = {}) => ({
  id: "r1",
  kind: "sale",
  number: "POS-1",
  order_id: "o1",
  session_id: "s1",
  issued_at: "2026-12-09T10:00:00Z",
  grand_total: "300.00",
  discount_total: "0.00",
  refunded_total: "0.00",
  returned_units: 0,
  pieces: 3,
  customer_name: "عميلة",
  payment_methods: ["cash"],
  fully_returned: false,
  lines: [{ sku: "SH-1", title: "قميص", quantity: 3, variant_id: "v1", total: "300.00", unit_price: "100.00" }],
  ...over,
});

describe("a voided sale is not a sale (C-01)", () => {
  it("list row maps cancelled order status to «ملغاة» status", () => {
    expect(rowFromList(listRow({ order_status: "cancelled" })).status).toBe("cancelled");
    expect(rowFromList(listRow({ order_status: "completed" })).status).toBe("paid");
  });

  it("detail status is cancelled whatever came back", () => {
    expect(statusOf({ status: "cancelled", fully_returned: true }, [{ returnedQty: 3 }])).toBe("cancelled");
  });

  it("totals keep voided money and pieces out, with their own figure", () => {
    const rows = [
      rowFromList(listRow()),
      rowFromList(listRow({ id: "r2", order_id: "o2", grand_total: "200.00", pieces: 2, order_status: "cancelled" })),
      rowFromList(listRow({ id: "r3", order_id: "o3", grand_total: "100.00", pieces: 1, exchange_return_receipt_id: "ret1" })),
    ];
    const t = totalsOf(rows);
    expect(t.total).toBe(400);
    expect(t.net).toBe(400);
    expect(t.pieces).toBe(4);
    expect(t.voided).toBe(200);
    expect(t.voidedCount).toBe(1);
    expect(t.exchangeTotal).toBe(100);
    expect(t.exchangeCount).toBe(1);
  });

  it("the returnable list never offers a voided sale", async () => {
    const client = {
      allReceipts: async () => [listRow(), listRow({ id: "r2", order_id: "o2", order_status: "cancelled" })],
      receipt: async () => { throw new Error("detail fan-out"); },
    };
    const rows = await fetchReturnableSales(client);
    expect(rows.map((r) => r.receipt.id)).toEqual(["r1"]);
  });
});

describe("logs page past the old caps (C-02/C-27)", () => {
  it("pageReceipts walks until a short page", async () => {
    const pages = [
      [{ id: "a" }, { id: "b" }],
      [{ id: "c" }, { id: "d" }],
      [{ id: "e" }],
    ];
    const rows = await pageReceipts(async (_limit, offset) => pages[offset / 2] ?? [], { pageSize: 2 });
    expect(rows.map((r) => r.id)).toEqual(["a", "b", "c", "d", "e"]);
  });

  it("a repeated page (older backend ignoring offset) ends the walk", async () => {
    const rows = await pageReceipts(async () => [{ id: "a" }, { id: "b" }], { pageSize: 2 });
    expect(rows.map((r) => r.id)).toEqual(["a", "b"]);
  });

  it("fetchAllReceiptRows falls back to paged sessions on a 404 (deploy skew)", async () => {
    const sessions = Array.from({ length: 60 }, (_, i) => ({ id: `s${i}` }));
    const client = {
      allReceipts: async () => { const e = new Error("not found"); e.status = 404; throw e; },
      listSessions: async (q) => {
        const offset = Number(new URLSearchParams(q).get("offset"));
        return sessions.slice(offset, offset + 50);
      },
      receipts: async (id) => [{ id: `r-${id}`, kind: "sale", session_id: id }],
    };
    const rows = await fetchAllReceiptRows(client);
    expect(rows).toHaveLength(60); // past the old 50-session truncation
  });
});

describe("shop currency, not hard-coded pounds (C-04)", () => {
  it("exchange settlement summary speaks the shop's currency and language", () => {
    setShopCurrency("SAR");
    try {
      const ar = settlementSummary({ settlement: "collected", settled_amount: "50.00" });
      expect(ar).toContain("ر.س");
      expect(ar).not.toContain("ج.م");
      const en = settlementSummary({ settlement: "refunded", settled_amount: "50.00" }, "en");
      expect(en).toContain("Refunded");
      expect(en).not.toContain("اترد");
    } finally {
      setShopCurrency("");
    }
  });
});

describe("CSV export cannot inject formulas (C-12)", () => {
  it("text cells led by = + - @ are guarded, numbers stay numbers", () => {
    expect(csvCell("=2+5")).toBe(`"'=2+5"`);
    expect(csvCell("+SUM(A1)")).toBe(`"'+SUM(A1)"`);
    expect(csvCell("@cmd")).toBe(`"'@cmd"`);
    expect(csvCell(-50)).toBe(`"-50"`);
    expect(csvCell("عميلة")).toBe(`"عميلة"`);
  });

  it("buildCsv quotes and guards every cell", () => {
    const csv = buildCsv([{ header: "العميل", key: "name" }], [{ name: "=HYPERLINK(1)" }]);
    expect(csv).toContain(`"'=HYPERLINK(1)"`);
  });
});
