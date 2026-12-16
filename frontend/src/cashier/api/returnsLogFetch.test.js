import { describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { fetchReturnsLog } from "./usePosSale";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async (path) => {
    if (path === "/pos/receipts?limit=200&offset=0")
      return [
        {
          id: "s1", kind: "sale", number: "POS-1", order_id: "o1", session_id: "A",
          issued_at: "2026-10-20T09:00:00Z", grand_total: "100.00", lines: [],
        },
        {
          id: "r1", kind: "return", number: "POS-RET-1", order_id: "o1", session_id: "A",
          issued_at: "2026-10-20T10:00:00Z", grand_total: "100.00",
          lines: [{ quantity: 1, total: "50.00", title: "قميص", sku: "SH-1" }],
        },
      ];
    throw new Error("unexpected path " + path);
  }),
}));

// Goes through the REAL posApi (no hand-made fake client), so a renamed client method fails here, not in the browser.
describe("fetchReturnsLog (real posApi)", () => {
  it("reads every shift in one paged request and links the sale receipt of the same order", async () => {
    const rows = await fetchReturnsLog();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ number: "POS-RET-1", invoiceNumber: "POS-1", saleReceiptId: "s1", sessionId: "A", amount: 50, qty: 1 });
    // No per-session fan-out and no per-return detail read.
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith("/pos/receipts?limit=200&offset=0", { headers: {} });
  });
});
