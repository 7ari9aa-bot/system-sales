import { describe, expect, it } from "vitest";
import { fetchAllShiftSales, fetchReturnableSales } from "./usePosSale";

/** A fake posApi: two sessions, one sale each, details shaped like the real ones. */
function fakeClient() {
  return {
    listSessions: async () => [{ id: "s1" }, { id: "s2" }],
    receipts: async (id) => (id === "s1" ? [{ id: "r1", kind: "sale" }] : [{ id: "r2", kind: "sale" }, { id: "r3", kind: "return" }]),
    receipt: async (id) => ({
      receipt: { id, number: `INV-${id}`, issued_at: id === "r1" ? "2026-12-03T10:00:00Z" : "2026-12-02T10:00:00Z", status: "completed" },
      order: { id: `o-${id}`, grand_total: "100.00", status: "completed" },
      lines: [{ quantity: 1, unit_price: "100.00", returned_qty: 0 }],
      payments: [{ method: "cash", amount: "100.00" }],
    }),
  };
}

describe("fetchAllShiftSales", () => {
  it("reads every shift at once, newest first, and keeps each row's own session", async () => {
    const rows = await fetchAllShiftSales(fakeClient());
    expect(rows.map((r) => r.id)).toEqual(["r1", "r2"]);
    expect(rows.find((r) => r.id === "r1").sessionId).toBe("s1");
    expect(rows.find((r) => r.id === "r2").sessionId).toBe("s2");
  });

  it("leaves return receipts to the returns screens", async () => {
    const rows = await fetchAllShiftSales(fakeClient());
    expect(rows.some((r) => r.id === "r3")).toBe(false);
  });

  it("uses the sessions it was handed instead of listing them again", async () => {
    const client = fakeClient();
    client.listSessions = async () => {
      throw new Error("must not list");
    };
    const rows = await fetchAllShiftSales(client, [{ id: "s1" }]);
    expect(rows.map((r) => r.id)).toEqual(["r1"]);
  });
});

describe("fetchReturnableSales", () => {
  it("reads every shift at once, newest first — the read-only quick-pick list", async () => {
    const rows = await fetchReturnableSales(fakeClient());
    expect(rows.map((r) => r.receipt.id)).toEqual(["r1", "r2"]);
  });

  it("leaves return receipts out of the returnable list", async () => {
    const rows = await fetchReturnableSales(fakeClient());
    expect(rows.some((r) => r.receipt.id === "r3")).toBe(false);
  });

  it("uses the sessions it was handed instead of listing them again", async () => {
    const client = fakeClient();
    client.listSessions = async () => {
      throw new Error("must not list");
    };
    const rows = await fetchReturnableSales(client, [{ id: "s2" }]);
    expect(rows.map((r) => r.receipt.id)).toEqual(["r2"]);
  });
});

describe("fetchAllShiftSales with complete list rows (speed round 2)", () => {
  it("never reads a receipt detail: the list row carries the log facts", async () => {
    const client = {
      listSessions: async () => [{ id: "s1" }],
      receipts: async () => [
        {
          id: "r1", kind: "sale", number: "POS-1", order_id: "o1", session_id: "s1",
          issued_at: "2026-12-03T10:00:00Z", grand_total: "150.00", refunded_total: "50.00",
          returned_units: 1, pieces: 3, customer_name: "عميلة", payment_methods: ["cash"],
          fully_returned: false, lines: [{ sku: "SH-1", title: "قميص", quantity: 3 }],
        },
      ],
      receipt: async () => { throw new Error("detail fan-out is back"); },
    };
    const rows = await fetchAllShiftSales(client);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({
      number: "POS-1", total: 150, returnedTotal: 50, netTotal: 100,
      pieces: 3, piecesNet: 2, customerName: "عميلة", payment: "cash",
      status: "partial_return", sessionId: "s1", receipt: null,
    });
    expect(rows[0].items[0]).toMatchObject({ code: "SH-1", name: "قميص" });
  });
});
