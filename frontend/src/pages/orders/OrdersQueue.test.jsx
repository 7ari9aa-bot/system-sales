import { describe, expect, it } from "vitest";
import { rowBadge, statusTone } from "./OrdersQueue";

// The queue row earns exactly one badge: how the order leaves / where its
// cash is. Pin the precedence so the extraction (and future splits) can
// never quietly reorder money vs problem vs pickup.
describe("orders queue row badge", () => {
  const base = { channel: "whatsapp", status: "shipped", fulfillment_type: "delivery" };

  it("counter sale outranks everything", () => {
    expect(rowBadge({ ...base, channel: "pos", refund_due: "10.00" }, true, "all")?.text).toBe("بيع كاشير");
  });

  it("refund due outranks problem stage and courier cash", () => {
    const order = { ...base, refund_due: "10.00", cod_awaiting_settlement: "5.00" };
    expect(rowBadge(order, false, "problem")).toEqual({ tone: "danger", text: "Refund due" });
  });

  it("courier-held cash outranks pickup and remaining", () => {
    const order = { ...base, cod_awaiting_settlement: "5.00", remaining: "20.00", fulfillment_type: "pickup" };
    expect(rowBadge(order, false, "cod")?.text).toBe("COD not settled");
  });

  it("fully paid delivery earns no badge", () => {
    expect(rowBadge({ ...base, remaining: "0.00" }, true, "cod")).toBeNull();
  });

  it("status tones stay stable", () => {
    expect(statusTone("pending")).toBe("warning");
    expect(statusTone("completed")).toBe("success");
    expect(statusTone("returned")).toBe("danger");
    expect(statusTone("whatever")).toBe("neutral");
  });
});
