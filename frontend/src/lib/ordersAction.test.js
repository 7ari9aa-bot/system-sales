import { describe, expect, it } from "vitest";
import {
  ORDER_STAGES,
  SHIPMENT_ACTIONS,
  addressFields,
  ageInfo,
  canEditShipping,
  canPartialReturn,
  canReturnOrder,
  confirmBlockers,
  cappedAmount,
  contentBoundKey,
  centsMoney,
  codStages,
  describeError,
  formatOrderDate,
  isCounterSale,
  isRefundablePayment,
  itemsSummaryText,
  localizeHistoryNote,
  mayHandleOrderMoney,
  mayWriteOrders,
  messagePreview,
  moneyCents,
  needsCodAction,
  nextAction,
  parseItemVariant,
  placeLabel,
  queueCsv,
  refundableCents,
  resolveStage,
  returnableQuantity,
  shipBlockers,
  stageForOrder,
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

describe("the stage workflow", () => {
  it("is one connected rail ending in all", () => {
    expect(ORDER_STAGES.map((stage) => stage.id)).toEqual([
      "confirm",
      "pick",
      "ship",
      "cod",
      "problem",
      "all",
    ]);
  });

  it("resolves the stage from the URL, old tabs included", () => {
    expect(resolveStage(new URLSearchParams("stage=cod"))).toBe("cod");
    expect(resolveStage(new URLSearchParams("stage=nope"))).toBe("confirm");
    expect(resolveStage(new URLSearchParams("tab=all"))).toBe("all");
    expect(resolveStage(new URLSearchParams("tab=prepare"))).toBe("pick");
    expect(resolveStage(new URLSearchParams(""))).toBe("confirm");
  });

  it("walks the lifecycle, money first once the parcel is out", () => {
    expect(nextAction({ status: "pending" })).toBe("confirm");
    expect(nextAction({ status: "confirmed" })).toBe("prepare");
    expect(nextAction({ status: "processing", fulfillment_type: "delivery" })).toBe("ship");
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

  it("a pickup order is handed over at the branch, never shipped", () => {
    const pickup = { status: "processing", fulfillment_type: "pickup" };
    expect(nextAction(pickup)).toBe("pickup_handover");
    expect(canEditShipping(pickup)).toBe(false);
    expect(canEditShipping({ status: "processing", fulfillment_type: "delivery" })).toBe(true);
    expect(canEditShipping({ status: "shipped", fulfillment_type: "delivery" })).toBe(false);
    expect(placeLabel({ ...pickup, pickup_point_name: "فرع وسط البلد" }, true)).toBe(
      "فرع وسط البلد",
    );
  });

  it("counter sales need no action and belong to all only", () => {
    const counter = { channel: "pos", status: "confirmed", remaining: "110.00" };
    expect(isCounterSale(counter)).toBe(true);
    expect(nextAction(counter)).toBe("none");
    expect(stageForOrder(counter)).toBe("all");
    expect(canReturnOrder(counter)).toBe(false);
    expect(needsCodAction({ channel: "pos", status: "completed", remaining: "110.00" })).toBe(
      false,
    );
    // The same confirmed shape from online still needs preparation.
    expect(nextAction({ channel: "website", status: "confirmed" })).toBe("prepare");
    expect(stageForOrder({ status: "pending" })).toBe("confirm");
  });

  it("shipment exits include the problem doors from every pre-delivery state", () => {
    expect(SHIPMENT_ACTIONS.pending).toEqual(["picked_up", "failed", "returned"]);
    expect(SHIPMENT_ACTIONS.picked_up).toEqual(["in_transit", "failed", "returned"]);
    expect(SHIPMENT_ACTIONS.in_transit).toEqual(["delivered", "failed", "returned"]);
    expect(SHIPMENT_ACTIONS.delivered).toEqual([]);
    expect(canReturnOrder({ status: "shipped" })).toBe(true);
    // Delivered orders return through the partial door (item 14).
    expect(canReturnOrder({ status: "delivered" })).toBe(false);
    expect(canPartialReturn({ status: "delivered" })).toBe(true);
    expect(canPartialReturn({ status: "completed" })).toBe(true);
    expect(canPartialReturn({ status: "shipped" })).toBe(false);
    expect(canPartialReturn({ status: "completed", channel: "pos" })).toBe(false);
    expect(canReturnOrder({ status: "processing" })).toBe(false);
  });

  it("14-17: failed parcel is a problem, gates and returnable counts", () => {
    expect(
      nextAction({ status: "shipped", latest_shipment_status: "failed" }),
    ).toBe("shipment_problem");
    expect(
      stageForOrder({ status: "shipped", latest_shipment_status: "returned" }),
    ).toBe("problem");
    expect(
      stageForOrder({ status: "completed", refund_due: "20.00" }),
    ).toBe("problem");
    expect(
      canEditShipping(
        { status: "shipped", fulfillment_type: "delivery" },
        { status: "failed" },
      ),
    ).toBe(true);
    expect(confirmBlockers({ gate_blockers: ["address", "picking"] })).toEqual([
      "address",
    ]);
    expect(shipBlockers({ gate_blockers: ["address", "picking", "deposit"] })).toEqual([
      "address",
      "picking",
      "deposit",
    ]);
    expect(returnableQuantity({ quantity: 3, returned_quantity: 1 })).toBe(2);
  });

  it("COD is three stages: due, collected, settled", () => {
    expect(
      codStages({ remaining: "10.00", cod_awaiting_settlement: "20.00", cod_settled: "5.00" }),
    ).toEqual({
      due: 3500,
      collected: 2500,
      settled: 500,
      remaining: 1000,
      awaiting: 2000,
      refunded: 0,
    });
    expect(codStages({})).toEqual({
      due: 0,
      collected: 0,
      settled: 0,
      remaining: 0,
      awaiting: 0,
      refunded: 0,
    });
    // 500 due, 500 settled, 100 refunded against the COD money: the
    // refund puts 100 back into remaining, and due stays 500 — it
    // must not overstate to 600.
    expect(
      codStages({
        remaining: "100.00",
        cod_awaiting_settlement: "0.00",
        cod_settled: "500.00",
        cod_refunded: "100.00",
      }).due,
    ).toBe(50000);
  });

  it("only captured money is refundable", () => {
    expect(isRefundablePayment({ status: "captured" })).toBe(true);
    expect(isRefundablePayment({ status: "partially_refunded" })).toBe(true);
    expect(isRefundablePayment({ status: "authorized" })).toBe(false);
    expect(isRefundablePayment({ status: "pending" })).toBe(false);
  });
});

describe("row reading aids", () => {
  it("age in Arabic words, late at two days", () => {
    const now = new Date("2026-12-24T12:00:00Z");
    expect(ageInfo("2026-12-24T11:20:00Z", true, now).text).toBe("منذ 40 دقيقة");
    expect(ageInfo("2026-12-24T10:00:00Z", true, now).text).toBe("منذ ساعتين");
    expect(ageInfo("2026-12-23T12:00:00Z", true, now)).toEqual({
      text: "منذ يوم",
      late: false,
    });
    expect(ageInfo("2026-12-21T12:00:00Z", true, now)).toEqual({
      text: "منذ 3 أيام",
      late: true,
    });
    expect(ageInfo("2026-12-21T12:00:00Z", false, now).text).toBe("3 days ago");
    expect(ageInfo(null, true, now).text).toBe("");
    // Late is per stage: 5h unconfirmed is late, 5h of courier cash is not.
    expect(ageInfo("2026-12-24T07:00:00Z", true, now, "confirm").late).toBe(true);
    expect(ageInfo("2026-12-24T07:00:00Z", true, now, "cod").late).toBe(false);
    expect(ageInfo("2026-12-21T11:00:00Z", true, now, "cod").late).toBe(true);
  });

  it("Arabic month dates on the Cairo day", () => {
    expect(formatOrderDate("2026-12-24T10:00:00Z", true)).toContain("ديسمبر");
    expect(formatOrderDate("2026-12-24T10:00:00Z", true)).toContain("24");
    expect(formatOrderDate("not-a-date", true)).toBe("");
  });

  it("size and colour come out of the title, size out of the SKU", () => {
    expect(parseItemVariant({ title: "عباية سودا مطرزة · أسود · L", sku: "AB-1" })).toEqual({
      name: "عباية سودا مطرزة",
      variant: "أسود · L",
    });
    expect(parseItemVariant({ title: "قميص", sku: "SH-WHT-XL" })).toEqual({
      name: "قميص",
      variant: "XL",
    });
    expect(parseItemVariant({ title: "طرحة", sku: "SC-9" })).toEqual({
      name: "طرحة",
      variant: "",
    });
  });

  it("address fields are labelled and stably ordered", () => {
    expect(
      addressFields(
        { landmark: "جنب الجامع", city: "الجيزة", address: "12 شارع فيصل", gate_code: "4411" },
        true,
      ),
    ).toEqual([
      { key: "city", label: "المدينة", value: "الجيزة" },
      { key: "address", label: "العنوان", value: "12 شارع فيصل" },
      { key: "landmark", label: "علامة مميزة", value: "جنب الجامع" },
      { key: "gate_code", label: "gate_code", value: "4411" },
    ]);
    expect(addressFields(null, true)).toEqual([]);
  });

  it("CSV exports exactly the rows handed in, escaped", () => {
    const csv = queueCsv(
      [
        {
          number: "ORD-1",
          customer_name: "أم يوسف, الشاذلي",
          customer_phone: "0100",
          status: "shipped",
          channel: "whatsapp",
          fulfillment_type: "delivery",
          pieces_count: 3,
          grand_total: "100.00",
          remaining: "100.00",
          cod_awaiting_settlement: "0.00",
          currency: "EGP",
          created_at: "2026-12-24T10:00:00Z",
        },
      ],
      true,
    );
    const lines = csv.split("\n");
    expect(lines).toHaveLength(2);
    expect(lines[0]).toContain("رقم الطلب");
    expect(lines[1]).toContain('"أم يوسف, الشاذلي"');
    expect(lines[1]).toContain("تم الشحن");
    expect(lines[0]).toContain("الأصناف (مقاس/لون)");
    expect(lines[0]).toContain("استرداد مستحق");
  });

  it("message preview names the order and the due amount, sends nothing", () => {
    const text = messagePreview(
      { status: "shipped", number: "ORD-9", customer_name: "سارة", remaining: "50.00" },
      true,
      "50 ج.م",
    );
    expect(text).toContain("ORD-9");
    expect(text).toContain("50 ج.م");
  });
});

describe("stageForOrder mirrors the server predicates", () => {
  it("shipped/delivered are cod, completed only with money", () => {
    expect(stageForOrder({ status: "shipped", remaining: "0.00" })).toBe("cod");
    expect(stageForOrder({ status: "delivered", remaining: "0.00" })).toBe("cod");
    expect(stageForOrder({ status: "completed", remaining: "10.00" })).toBe("cod");
    expect(
      stageForOrder({ status: "completed", cod_awaiting_settlement: "10.00" }),
    ).toBe("cod");
    expect(stageForOrder({ status: "completed", remaining: "0.00" })).toBe("all");
  });

  it("returned is problem only while money is held, refunded is all", () => {
    expect(stageForOrder({ status: "returned" })).toBe("all");
    expect(
      stageForOrder({ status: "returned", cod_awaiting_settlement: "10.00" }),
    ).toBe("problem");
    expect(stageForOrder({ status: "returned", refundable: "10.00" })).toBe("problem");
    expect(stageForOrder({ status: "returned", refundable: "0.00" })).toBe("all");
    expect(stageForOrder({ status: "refunded" })).toBe("all");
  });

  it("refundable remainder is amount minus already refunded", () => {
    expect(refundableCents({ amount: "40.00", refunded: "15.00" })).toBe(2500);
    expect(refundableCents({ amount: "40.00" })).toBe(4000);
    expect(refundableCents({ amount: "40.00", refunded: "45.00" })).toBe(0);
  });

  it("items summary joins the array the API sends", () => {
    expect(
      itemsSummaryText([
        { title: "عباية سودا", sku: "AB-1", quantity: 2 },
        { title: "طرحة", sku: "SC-9", quantity: 1 },
      ]),
    ).toBe("عباية سودا ×2، طرحة");
    // Legacy titles without the choice get size/colour appended;
    // titles already naming them are not doubled.
    expect(itemsSummaryText([{ title: "هودي", quantity: 1, size: "L", color: "أسود" }])).toBe("هودي - أسود / L");
    expect(itemsSummaryText([{ title: "هودي - أسود / L", quantity: 1, size: "L", color: "أسود" }])).toBe("هودي - أسود / L");
    expect(itemsSummaryText("legacy string")).toBe("legacy string");
    expect(itemsSummaryText(null)).toBe("");
  });

  it("place label uses the row's city/governorate fields", () => {
    expect(
      placeLabel({ fulfillment_type: "delivery", city: "المنصورة" }, true),
    ).toBe("المنصورة");
    expect(
      placeLabel({ fulfillment_type: "delivery", governorate: "الدقهلية" }, true),
    ).toBe("الدقهلية");
  });

  it("CSV cells cannot become spreadsheet formulas", () => {
    const csv = queueCsv(
      [
        {
          number: "=2+5",
          customer_name: " @SUM(A1:A9)",
          customer_phone: "+20100",
          status: "shipped",
          channel: "whatsapp",
          fulfillment_type: "delivery",
          pieces_count: 1,
          grand_total: "10.00",
          remaining: "0.00",
          cod_awaiting_settlement: "0.00",
          currency: "EGP",
          created_at: "2026-12-24T10:00:00Z",
        },
      ],
      false,
    );
    const row = csv.split("\n")[1];
    expect(row).toContain("'=2+5");
    expect(row).toContain("' @SUM(A1:A9)");
    expect(row).toContain("'+20100");
  });

  it("errors get an Arabic headline, English stays secondary", () => {
    const conflict = Object.assign(new Error("order version conflict"), {
      code: "conflict",
    });
    const described = describeError(conflict, true, "فشل الإجراء.", "Action failed.");
    expect(described.headline).toContain("اتغيّر");
    expect(described.detail).toBe("order version conflict");

    const unknown = describeError(
      new Error("something exploded"),
      true,
      "فشل الإجراء.",
      "Action failed.",
    );
    expect(unknown).toEqual({ headline: "فشل الإجراء.", detail: "something exploded" });

    const arabic = describeError(new Error("الخادم مش بيرد"), true, "فشل.", "Failed.");
    expect(arabic).toEqual({ headline: "الخادم مش بيرد", detail: null });
  });
});

describe("write courtesy gate", () => {
  it("fails closed: unknown permissions show no action buttons", () => {
    expect(mayWriteOrders(null)).toBe(false);
    expect(mayWriteOrders({ unknown: true })).toBe(false);
    expect(mayWriteOrders({ permissions: new Set(["orders:write"]) })).toBe(true);
    expect(mayWriteOrders({ permissions: new Set(["orders:read"]) })).toBe(false);
  });

  it("money is its own grant, separate from picking", () => {
    expect(mayHandleOrderMoney(null)).toBe(false);
    expect(mayHandleOrderMoney({ unknown: true })).toBe(false);
    expect(mayHandleOrderMoney({ permissions: new Set(["orders:write"]) })).toBe(false);
    expect(mayHandleOrderMoney({ permissions: new Set(["orders:money"]) })).toBe(true);
  });

  it("a cancelled order still holding money belongs to problems", () => {
    expect(stageForOrder({ status: "cancelled", refund_due: "40.00" })).toBe("problem");
    expect(
      stageForOrder({ status: "cancelled", cod_awaiting_settlement: "40.00" }),
    ).toBe("problem");
    expect(stageForOrder({ status: "cancelled", refund_due: "0.00" })).toBe("all");
    expect(stageForOrder({ status: "pending", channel: null })).toBe("problem");
    expect(nextAction({ status: "cancelled", refund_due: "40.00" })).toBe("refund_due");
    expect(
      nextAction({ status: "cancelled", cod_awaiting_settlement: "40.00" }),
    ).toBe("settle_cod");
  });
});

describe("history note localisation", () => {
  it("translates machine notes, passes human notes through", () => {
    expect(localizeHistoryNote("paid via cash", true)).toBe("دفع نقدًا");
    expect(localizeHistoryNote("paid via card", false)).toBe("Paid via card");
    expect(localizeHistoryNote("sale recorded", true)).toBe("اتسجلت البيعة");
    expect(localizeHistoryNote("العميل طلب التأجيل", true)).toBe("العميل طلب التأجيل");
    expect(placeLabel({ channel: "pos" }, true)).toBe("في المحل");
  });
});

describe("content-bound idempotency key", () => {
  it("reuses the key for a retry of the same content, remints on edit", () => {
    let n = 0;
    const mint = () => `key-${++n}`;
    const first = contentBoundKey(null, "return:item:1", mint);
    expect(first.key).toBe("key-1");
    // Retry after a failed/ambiguous submit: same content, same key.
    expect(contentBoundKey(first, "return:item:1", mint)).toBe(first);
    // Edited quantity or mode: a new request needs a new key.
    expect(contentBoundKey(first, "return:item:2", mint).key).toBe("key-2");
    expect(contentBoundKey(first, "exchange:item:1", mint).key).toBe("key-3");
  });
});
