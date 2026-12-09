import { describe, expect, it } from "vitest";
import { receiptFromApi } from "./receiptAdapter";
import { rowFromDetail, totalsOf } from "./salesLog";

// UX pass part 2, findings 6/7/10: the printed receipt showed only
// name/qty/price/total/shop — no colour/size, no tax line — and a customer
// name typed at the till never reached the return/log (the sale read as
// «زبون نقدي»). The server line already carries size/color/extra and the
// order its customer_name; the adapter discarded all of it.
const api = {
  receipt: { id: "r1", number: "POS-2026-0001", kind: "sale", issued_at: "2026-12-08T09:00:00+00:00", tendered_amount: null, change_amount: null },
  order: {
    id: "o1", number: "ORD-1", grand_total: "110.00", discount_total: "0.00", currency: "EGP",
    fully_returned: true, customer_name: "عميل اختبار UX",
    tax_total: "0.00", tax_included: "14.47", returned_total: "110.00",
  },
  lines: [{ variant_id: "v1", title: "قميص اختبار UX", sku: "S1", quantity: 1, unit_price: "110.00", total: "110.00", returned_qty: 1, size: "M", color: "أسود", extra: {} }],
  tenders: [],
  shop: { shop_name: "Ybsbys43", address: "القاهرة", phone: "01000000000", show_tax_detail: true },
};

describe("receipt variant, tax, customer, returns (findings 6/7/10)", () => {
  it("carries the combination (colour/size) on each line", () => {
    const r = receiptFromApi(api, {});
    expect(r.items[0]).toMatchObject({ color: "أسود", size: "M" });
  });

  it("names the customer from the server record when the screen passed none", () => {
    expect(receiptFromApi(api, {}).customerName).toBe("عميل اختبار UX");
    expect(receiptFromApi(api, { customerName: "اسم الشاشة" }).customerName).toBe("اسم الشاشة");
  });

  it("carries tax: included-in-price and added-on-top are different lines", () => {
    const r = receiptFromApi(api, {});
    expect(r.taxIncluded).toBe(14.47);
    expect(r.taxTotal).toBe(0);
    const added = receiptFromApi(
      { ...api, order: { ...api.order, tax_total: "15.40", tax_included: "0.00" } }, {},
    );
    expect(added.taxTotal).toBe(15.4);
    expect(added.taxIncluded).toBe(0);
  });

  it("carries what came back, so net is never guessed from the gross", () => {
    const r = receiptFromApi(api, {});
    expect(r.returnedTotal).toBe(110);
    expect(r.netTotal).toBe(0);
  });

  it("sales-log row and totals separate gross, returns and net (finding 10)", () => {
    const row = rowFromDetail(api);
    expect(row).toMatchObject({ total: 110, returnedTotal: 110, netTotal: 0, pieces: 1, piecesNet: 0, customerName: "عميل اختبار UX" });
    expect(totalsOf([row])).toEqual({ total: 110, returned: 110, net: 0, pieces: 1, piecesNet: 0, voided: 0, voidedCount: 0, exchangeTotal: 0, exchangeCount: 0 });
  });
});
