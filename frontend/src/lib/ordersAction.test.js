import { describe, expect, it } from "vitest";
import {
  cappedAmount,
  centsMoney,
  mayWriteOrders,
  moneyCents,
  needsCodAction,
  nextAction,
  ORDER_TABS,
} from "./ordersAction";

describe("money in integer cents", () => {
  it("parses Decimal strings exactly", () => {
    expect(moneyCents("40.00")).toBe(4000);
    expect(moneyCents("0.1")).toBe(10);
    expect(moneyCents("1250.75")).toBe(125075);
    expect(moneyCents("-3.50")).toBe(-350);
    expect(moneyCents("")).toBe(0);
    expect(moneyCents("abc")).toBe(0);
    expect(moneyCents(null)).toBe(0);
  });

  it("formats cents back to the API's Decimal string", () => {
    expect(centsMoney(4000)).toBe("40.00");
    expect(centsMoney(5)).toBe("0.05");
    expect(centsMoney(125075)).toBe("1250.75");
  });

  it("caps a typed amount at the remaining balance", () => {
    expect(cappedAmount("40", 4000)).toBe("40.00");
    expect(cappedAmount("40.01", 4000)).toBeNull();
    expect(cappedAmount("0", 4000)).toBeNull();
    expect(cappedAmount("-5", 4000)).toBeNull();
    expect(cappedAmount("1.234", 4000)).toBeNull();
    expect(cappedAmount("", 4000)).toBeNull();
  });
});

describe("the action queue", () => {
  it("walks the lifecycle, money first once the parcel is out", () => {
    expect(nextAction({ status: "pending" })).toBe("confirm");
    expect(nextAction({ status: "confirmed" })).toBe("prepare");
    expect(nextAction({ status: "processing" })).toBe("ship");
    expect(nextAction({ status: "shipped", remaining: "0.00" })).toBe("deliver");
    expect(nextAction({ status: "shipped", remaining: "40.00" })).toBe("collect_cod");
    expect(
      nextAction({ status: "delivered", remaining: "0.00", cod_awaiting_settlement: "40.00" }),
    ).toBe("settle_cod");
    expect(
      nextAction({ status: "delivered", remaining: "0.00", cod_awaiting_settlement: "0.00" }),
    ).toBe("complete");
    expect(
      nextAction({ status: "completed", remaining: "0.00", cod_awaiting_settlement: "10.00" }),
    ).toBe("settle_cod");
    expect(nextAction({ status: "cancelled" })).toBe("none");
    expect(nextAction({ status: "returned" })).toBe("none");
  });

  it("keeps the COD tab to cash still outside the shop", () => {
    expect(needsCodAction({ status: "delivered", remaining: "5.00" })).toBe(true);
    expect(
      needsCodAction({ status: "completed", remaining: "0.00", cod_awaiting_settlement: "5.00" }),
    ).toBe(true);
    expect(
      needsCodAction({ status: "completed", remaining: "0.00", cod_awaiting_settlement: "0.00" }),
    ).toBe(false);
    expect(needsCodAction({ status: "processing", remaining: "5.00" })).toBe(false);
  });

  it("opens on the needs-action tab", () => {
    expect(ORDER_TABS[0].id).toBe("action");
    expect(ORDER_TABS[0].statuses).toContain("processing");
    expect(ORDER_TABS[0].statuses).not.toContain("cancelled");
  });
});

describe("write courtesy gate", () => {
  it("unknown is not denial, a known grant decides", () => {
    expect(mayWriteOrders(null)).toBe(true);
    expect(mayWriteOrders({ unknown: true })).toBe(true);
    expect(mayWriteOrders({ permissions: new Set(["orders:write"]) })).toBe(true);
    expect(mayWriteOrders({ permissions: new Set(["orders:read"]) })).toBe(false);
  });
});
