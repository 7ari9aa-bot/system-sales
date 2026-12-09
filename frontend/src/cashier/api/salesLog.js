/**
 * Sales log rows from the shift's receipts. The list endpoint carries the
 * log facts itself (grand total, pieces, customer, payment methods, line
 * titles/skus — batched server-side), so a row needs no detail read; the
 * printed receipt is fetched on demand when the owner prints. What the
 * backend does NOT return (cashier name) is never invented.
 */
import { parseMoney } from "./money";
import { receiptFromApi } from "./receiptAdapter";

const num = (wire) => (wire === null || wire === undefined ? 0 : parseMoney(wire).minor / 100);
const PAYMENT_LABELS = { cash: "نقدي", card: "بطاقة", wallet: "محفظة إلكترونية", bank_transfer: "تحويل بنكي" };

export const dayOf = (iso) => String(iso).slice(0, 10);

/** Only sales are listed; refund/return receipts belong to the returns screens. */
export function saleReceipts(list) {
  return list.filter((r) => r.kind === "sale");
}

/** `extra.cashier` is the name of whoever ran the shift, when known. Unknown stays empty. */
export function rowFromDetail(detail, extra = {}) {
  const r = receiptFromApi(detail, extra);
  return {
    id: r.id,
    // The ORDER is what a void reverses (the receipt is its document), so the row carries it.
    orderId: r.orderId,
    number: r.number,
    date: r.date,
    pieces: r.pieces,
    piecesNet: r.pieces - r.items.reduce((n, i) => n + Number(i.returnedQty ?? 0), 0),
    total: r.total,
    returnedTotal: r.returnedTotal ?? 0,
    netTotal: r.netTotal ?? r.total,
    customerName: r.customerName,
    payment: r.payments.length > 1 ? "mixed" : (r.payments[0]?.method ?? null), // a new sale carries no payment: never invent "cash"
    paymentLabel: r.paymentLabel,
    status: r.status,
    isExchange: Boolean(detail.receipt?.exchange_return_receipt_id),
    // A void is refused once anything came back: the dialog says so before the server does.
    returnedQty: r.items.reduce((n, i) => n + Number(i.returnedQty ?? 0), 0),
    items: r.items,
    receipt: r,
  };
}

/** True when a list row carries the log facts (an older backend does not). */
export function listRowIsComplete(row) {
  return row != null && row.grand_total !== null && row.grand_total !== undefined;
}

/**
 * One sales-log row straight from the list endpoint — the same shape
 * rowFromDetail builds, minus the printable receipt (`receipt: null`;
 * printing fetches the detail then). Status mirrors statusOf: fully
 * returned wins, then any returned unit, else paid.
 */
export function rowFromList(row, extra = {}) {
  const total = num(row.grand_total);
  const returnedTotal = num(row.refunded_total);
  const pieces = Number(row.pieces ?? 0);
  const returnedQty = Number(row.returned_units ?? 0);
  const methods = row.payment_methods ?? [];
  return {
    id: row.id,
    orderId: row.order_id,
    number: row.number,
    date: row.issued_at,
    pieces,
    piecesNet: pieces - returnedQty,
    total,
    returnedTotal,
    netTotal: +(total - returnedTotal).toFixed(2),
    customerName: String(row.customer_name ?? "").trim() || "عميل نقدي",
    payment: methods.length > 1 ? "mixed" : (methods[0] ?? null),
    paymentLabel: methods.map((m) => PAYMENT_LABELS[m] ?? m).join(" + "),
    // A void cancels the order: «ملغاة», never a live sale in the totals.
    status: row.order_status === "cancelled" ? "cancelled" : row.fully_returned ? "returned" : returnedQty > 0 ? "partial_return" : "paid",
    isExchange: Boolean(row.exchange_return_receipt_id),
    returnedQty,
    cashier: extra.cashier ?? "",
    // Search reads code/name off the items, exactly like the detail rows.
    items: (row.lines ?? []).map((l) => ({ code: l.sku, name: l.title, qty: l.quantity })),
    receipt: null,
  };
}

export function filterRows(rows, { from, to, term, status }) {
  const t = (term ?? "").trim().toLowerCase();
  return rows.filter((row) => {
    const day = dayOf(row.date);
    if (from && day < from) return false;
    if (to && day > to) return false;
    if (status && row.status !== status) return false;
    if (!t) return true;
    return row.number.toLowerCase().includes(t) || row.items.some((i) => String(i.code ?? "").toLowerCase().includes(t) || String(i.name ?? "").toLowerCase().includes(t));
  });
}

/** Gross, what came back, and net — labelled apart, never one blended number (finding 10). */
export function totalsOf(rows) {
  return rows.reduce(
    (a, r) => {
      // A voided invoice is not a sale: it stays visible in the log with its
      // own voided figure, and never inflates gross/net/pieces.
      if (r.status === "cancelled") {
        return { ...a, voided: +(a.voided + r.total).toFixed(2), voidedCount: a.voidedCount + 1 };
      }
      return {
        ...a,
        total: +(a.total + r.total).toFixed(2),
        returned: +(a.returned + (r.returnedTotal ?? 0)).toFixed(2),
        net: +(a.net + (r.netTotal ?? r.total)).toFixed(2),
        pieces: a.pieces + r.pieces,
        piecesNet: a.piecesNet + (r.piecesNet ?? r.pieces),
        // Exchange replacements at full value, split out so a reader can see
        // how much of gross is replacement goods rather than new sales.
        exchangeTotal: +(a.exchangeTotal + (r.isExchange ? r.total : 0)).toFixed(2),
        exchangeCount: a.exchangeCount + (r.isExchange ? 1 : 0),
      };
    },
    { total: 0, returned: 0, net: 0, pieces: 0, piecesNet: 0, voided: 0, voidedCount: 0, exchangeTotal: 0, exchangeCount: 0 },
  );
}
