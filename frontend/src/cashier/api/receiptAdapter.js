/**
 * GET /pos/receipts/{id} -> the receipt the dialog prints. The record is built from the server's
 * copy, not from screen state, so a reprint after a reload shows exactly what was charged.
 * "paid" is what the customer handed over: cash tendered plus non-cash tenders. The server's
 * change is passed through, and paid - change always equals the order total.
 */
import { parseMoney } from "./money";
import { receiptShop } from "@/cashier/lib/receiptShop";

const num = (wire) => (wire === null || wire === undefined ? 0 : parseMoney(wire).minor / 100);
const LABELS = { cash: "نقدي", card: "بطاقة", wallet: "محفظة إلكترونية", bank_transfer: "تحويل بنكي" };

/** paid (= recorded, the key is historical) | partial_return | returned, from what was actually returned (per line), not one flag. */
export function statusOf(order, items) {
  // A void cancels the order: it is not a sale, whatever came back or not.
  if (order?.status === "cancelled") return "cancelled";
  if (order?.fully_returned) return "returned";
  return items.some((i) => (i.returnedQty ?? 0) > 0) ? "partial_return" : "paid";
}

export function receiptFromApi(data, { cashier = "", customerName = "", names = {} } = {}) {
  const { receipt, order, lines = [], tenders = [], shop } = data;
  const payments = tenders.map((t) => ({ method: t.method, label: LABELS[t.method] ?? t.method, amount: num(t.amount), status: t.status, provider: t.provider, referenceLast4: t.reference_last4 ?? null }));
  const nonCash = payments.filter((p) => p.method !== "cash").reduce((s, p) => s + p.amount, 0);
  const cashPaid = payments.filter((p) => p.method === "cash").reduce((s, p) => s + p.amount, 0);
  const change = num(receipt.change_amount);
  const tenderedCash = receipt.tendered_amount === null || receipt.tendered_amount === undefined ? cashPaid : num(receipt.tendered_amount);
  const items = lines.map((l) => {
    const price = num(l.unit_price);
    // The item's own discount, in money: gross (price x qty) minus what the line was charged. Taken from the
    // server's `total`, so it is exactly what was applied, whatever pct/rounding produced it.
    const lineTotal = num(l.total);
    const itemDiscount = Math.max(0, +(price * l.quantity - lineTotal).toFixed(2));
    return {
      lineId: l.variant_id,
      variantId: l.variant_id,
      // The server's line title is already "product - colour / size"; show it once. The live-sale `names`
      // map only carries the bare product name, so it must not override the full title.
      name: l.title ?? names[l.variant_id] ?? l.sku ?? "—",
      code: l.sku,
      // The combination the customer took home: the server line carries it,
      // and discarding it printed a receipt with no colour/size (finding 7).
      size: l.size ?? "",
      color: l.color ?? "",
      extra: l.extra ?? {},
      qty: l.quantity,
      price,
      discount: itemDiscount,
      total: lineTotal,
      returnedQty: l.returned_qty ?? 0,
    };
  });
  // Gross before ANY discount, the sum of the item discounts, and what is left of the order's discount
  // after them: that remainder is the invoice-level discount. `order.discount_total` holds BOTH, so showing
  // it as the invoice discount (and the post-discount lines as the sub-total) double-counted the items'.
  const subTotal = items.reduce((s, i) => s + i.price * i.qty, 0);
  const lineDiscount = items.reduce((s, i) => s + i.discount, 0);
  const allDiscount = num(order.discount_total);
  const invoiceDiscount = Math.max(0, +(allDiscount - lineDiscount).toFixed(2));
  return {
    id: receipt.id,
    orderId: order.id,
    number: receipt.number,
    orderNumber: order.number,
    date: receipt.issued_at,
    // The server resolves who sold it; the screen's guess is only a fallback.
    cashier: String(receipt.sold_by_name ?? "").trim() || cashier,
    // The server record names the buyer; the screen's label is only a
    // fallback for a sale just rung up. Without this a named sale read as
    // «عميل نقدي» in the log and on the return (finding 6).
    customerName: customerName.trim() || String(order.customer_name ?? "").trim() || "عميل نقدي",
    customerPhone: String(order.customer_phone ?? "").trim() || "—",
    customerId: order.customer_id ?? null,
    etaStatus: order.eta_status ?? null,
    etaReturnStatus: order.eta_return_status ?? null,
    voidReceiptNumber: order.void_receipt_number ?? null,
    exchangeReceiptNumber: order.exchange_receipt_number ?? null,
    items,
    pieces: items.reduce((s, i) => s + i.qty, 0),
    subTotal: +subTotal.toFixed(2),
    lineDiscount: +lineDiscount.toFixed(2),
    invoiceDiscount,
    discount: allDiscount,
    // A return/void document totals what THIS document gave back (its own lines),
    // never the original sale's grand total.
    total: ["return", "void"].includes(receipt.kind)
      ? +items.reduce((sum, i) => sum + i.total, 0).toFixed(2)
      : num(order.grand_total),
    // Tax the server froze on the order: tax_total was ADDED on top of the
    // total, tax_included is already inside it. Different receipt lines.
    taxTotal: num(order.tax_total),
    taxIncluded: num(order.tax_included),
    // What came back against this sale, from the return lines themselves,
    // so gross vs net is read, never guessed (finding 10).
    returnedTotal: num(order.returned_total),
    netTotal: +(num(order.grand_total) - num(order.returned_total)).toFixed(2),
    paid: +(tenderedCash + nonCash).toFixed(2),
    change,
    // A credit sale: what of THIS invoice went on account, what deposit it
    // consumed, and the customer's whole current debt. Without these the
    // printed receipt hid the balance behind paid-vs-total arithmetic.
    // Older replies without the block read as a plain paid sale.
    kind: receipt.kind ?? "sale",
    onAccount: num(order.account?.on_account),
    depositUsed: num(order.account?.deposit_used),
    customerBalance:
      order.account?.customer_balance === null || order.account?.customer_balance === undefined
        ? null
        : num(order.account.customer_balance),
    payments,
    hasPayment: payments.length > 0,
    paymentLabel: payments.map((p) => p.label).join(" + "),
    note: String(order.note ?? ""),
    status: statusOf(order, items),
    // What the owner set for this receipt: name, address, wording, paper, copies. The preview and the
    // printed copy both read it, so neither carries a policy of its own.
    shop: receiptShop(shop),
    currency: typeof order.currency === "string" && order.currency.trim() ? order.currency.trim() : "",
  };
}
