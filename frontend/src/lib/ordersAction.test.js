import { describe, expect, it } from "vitest";
import {
  cappedAmount,
  centsMoney,
  isCounterSale,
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

  it("keeps completed counter sales out of every work tab", () => {
    // A cashier sale ends "confirmed" at the till; by status alone it
    // would ask for preparation forever. Work tabs exclude the pos
    // channel server-side; "all" still shows it, labelled.
    for (const tab of ORDER_TABS.filter((entry) => entry.id !== "all")) {
      expect(tab.excludeChannels).toEqual(["pos"]);
    }
    expect(ORDER_TABS.find((entry) => entry.id === "all").excludeChannels).toBeUndefined();
    expect(isCounterSale({ channel: "pos", status: "confirmed" })).toBe(true);
    expect(isCounterSale({ channel: "website", status: "confirmed" })).toBe(false);
    expect(isCounterSale({ status: "confirmed" })).toBe(false);
    expect(nextAction({ channel: "pos", status: "confirmed", remaining: "110.00" })).toBe(
      "none",
    );
    expect(
      needsCodAction({ channel: "pos", status: "completed", remaining: "110.00" }),
    ).toBe(false);
    // The same confirmed shape from online still needs preparation.
    expect(nextAction({ channel: "website", status: "confirmed" })).toBe("prepare");
    expect(nextAction({ channel: "draft_cart", status: "pending" })).toBe("confirm");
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

describe("status-history note display", () => {
  it("maps the server's machine notes, never user text", async () => {
    const { historyNoteLabel } = await import("./ordersAction");
    expect(historyNoteLabel("paid via cash", true)).toBe("تم الدفع — نقدًا");
    expect(historyNoteLabel("paid via bank_transfer", true)).toBe("تم الدفع — تحويل بنكي");
    expect(historyNoteLabel("paid via cash", false)).toBe("Paid — Cash");
    expect(historyNoteLabel("sale recorded", true)).toBe("تم تسجيل البيعة");
    expect(historyNoteLabel("shipment recorded", true)).toBe("تم تسجيل الشحنة");
    expect(historyNoteLabel("carrier delivery confirmed", true)).toBe("أكدت شركة الشحن التسليم");
    expect(historyNoteLabel("fully refunded at the till", true)).toBe("استُرد بالكامل عند الكاشير");
    expect(historyNoteLabel("returned (delivery_failed)", true)).toBe("أُرجع — تعذر التسليم");
    // Unknown method / free text from staff stays verbatim: mapping must
    // never invent a meaning for words a person wrote.
    expect(historyNoteLabel("paid via cheque-9", true)).toBe("paid via cheque-9");
    expect(historyNoteLabel("العميل طلب التأجيل ليوم الخميس", true)).toBe("العميل طلب التأجيل ليوم الخميس");
    expect(historyNoteLabel(null, true)).toBeNull();
  });
});
