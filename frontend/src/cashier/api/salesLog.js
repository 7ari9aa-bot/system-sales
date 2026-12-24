/**
 * Sales log rows from the shift's receipts. The list endpoint carries the
 * log facts itself (grand total, pieces, customer, payment methods, line
 * titles/skus — batched server-side), so a row needs no detail read; the
 * printed receipt is fetched on demand when the owner prints. What the
 * backend does NOT return (cashier name) is never invented.
 */
import { parseMoney } from "./money";
import { receiptFromApi } from "./receiptAdapter";
import { shopDayOf } from "../lib/period";

const num = (wire) => (wire === null || wire === undefined ? 0 : parseMoney(wire).minor / 100);
const PAYMENT_LABELS = { cash: "نقدي", card: "بطاقة", wallet: "محفظة إلكترونية", bank_transfer: "تحويل بنكي" };

/** Cairo/shop day of an invoice instant — never the UTC slice (defect 1). */
export const dayOf = (iso) => shopDayOf(iso);
export const cairoDay = dayOf;

export const SALES_STATUS_OPTIONS = [
  { value: "", label: "كل الحالات" },
  { value: "paid", label: "مدفوعة" },
  { value: "partial", label: "متبقي عليها مبلغ" },
  { value: "partial_return", label: "مرتجع جزئي" },
  { value: "returned", label: "مرتجعة بالكامل" },
  { value: "cancelled", label: "ملغاة" },
  { value: "exchange", label: "استبدال" },
];

export const PAYMENT_FILTER_OPTIONS = [
  { value: "", label: "كل طرق الدفع" },
  { value: "cash", label: "نقدي" },
  { value: "card", label: "بطاقة" },
  { value: "wallet", label: "محفظة" },
  { value: "bank_transfer", label: "تحويل / إنستاباي" },
  { value: "account", label: "آجل على الحساب" },
  { value: "mixed", label: "مختلط" },
];

/** ETA e-receipt state in words a shop owner reads, never the raw code. */
export function etaLabel(row) {
  const ret = row?.etaReturnStatus;
  if (row?.status === "cancelled") {
    if (ret === "reported" || ret === "cleared") return "إيصال مرتجع الإلغاء اعتمدته المصلحة";
    if (ret) return "إيصال مرتجع للإلغاء قيد الإرسال للمصلحة";
    return "لا إيصال مرتجع عند المصلحة بعد — قيد المتابعة";
  }
  if (ret === "reported" || ret === "cleared") return "إيصال مرتجع معتمد";
  if (ret) return "إيصال مرتجع قيد الإرسال";
  const own = row?.etaStatus;
  if (own === "reported" || own === "cleared") return "اعتمدته مصلحة الضرائب";
  if (own === "rejected" || own === "failed") return "الإيصال الإلكتروني متعثر — يحتاج متابعة";
  if (own) return "قيد التحقق لدى المصلحة";
  return "";
}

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
    customerId: detail.order?.customer_id ?? null,
    customerPhone: detail.order?.customer_phone ?? "",
    cashier: r.cashier ?? extra.cashier ?? "",
    payments: r.payments ?? [],
    remaining: r.onAccount > 0 ? Math.max(0, +(r.onAccount - 0).toFixed(2)) : 0,
    etaStatus: detail.order?.eta_status ?? null,
    etaReturnStatus: detail.order?.eta_return_status ?? null,
    voidReceiptNumber: detail.order?.void_receipt_number ?? null,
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
  const payments = (row.payments ?? []).map((pay) => ({
    method: pay.method,
    label: PAYMENT_LABELS[pay.method] ?? pay.method,
    amount: num(pay.amount),
    status: pay.status,
    provider: pay.provider,
    referenceLast4: pay.reference_last4 ?? null,
  }));
  const remaining = num(row.remaining);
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
    customerId: row.customer_id ?? null,
    customerPhone: row.customer_phone ?? "",
    payments,
    remaining,
    etaStatus: row.eta_status ?? null,
    etaReturnStatus: row.eta_return_status ?? null,
    voidReceiptNumber: row.void_receipt_number ?? null,
    payment: remaining > 0 && methods.length === 0 ? "account" : methods.length > 1 ? "mixed" : (methods[0] ?? null),
    paymentLabel:
      payments.length > 0
        ? payments
            .map((pay) => pay.label + (pay.referenceLast4 ? ` ••${pay.referenceLast4}` : ""))
            .join(" + ") + (remaining > 0 ? " + آجل" : "")
        : methods.map((m) => PAYMENT_LABELS[m] ?? m).join(" + ") || (remaining > 0 ? "آجل على الحساب" : ""),
    // A void cancels the order: «ملغاة», never a live sale in the totals.
    status:
      row.order_status === "cancelled"
        ? "cancelled"
        : row.fully_returned
          ? "returned"
          : returnedQty > 0
            ? "partial_return"
            : remaining > 0
              ? "partial"
              : "paid",
    isExchange: Boolean(row.exchange_return_receipt_id),
    returnedQty,
    cashier: String(row.sold_by_name ?? "").trim() || extra.cashier || "",
    sessionId: row.session_id ?? extra.sessionId ?? null,
    // Search reads code/name off the items, exactly like the detail rows.
    items: (row.lines ?? []).map((l) => ({ code: l.sku, name: l.title, qty: l.quantity })),
    receipt: null,
  };
}

export function filterRows(rows, { from, to, term, status, payment, sessionId } = {}) {
  const t = (term ?? "").trim().toLowerCase();
  return rows.filter((row) => {
    const day = dayOf(row.date);
    if (from && day < from) return false;
    if (to && day > to) return false;
    if (sessionId && row.sessionId !== sessionId) return false;
    if (status === "exchange") {
      if (!row.isExchange) return false;
    } else if (status === "partial") {
      if (!(row.remaining > 0) || row.status === "cancelled") return false;
    } else if (status && row.status !== status) return false;
    if (payment === "account") {
      if (!(row.remaining > 0)) return false;
    } else if (payment === "mixed") {
      if (row.payment !== "mixed") return false;
    } else if (payment && !(row.payments ?? []).some((pay) => pay.method === payment) && row.payment !== payment) {
      return false;
    }
    if (!t) return true;
    const haystack = [
      row.number,
      row.customerName,
      row.customerPhone,
      row.cashier,
      row.paymentLabel,
      ...(row.payments ?? []).map((pay) => pay.referenceLast4 ?? ""),
    ]
      .join(" ")
      .toLowerCase();
    return (
      haystack.includes(t) ||
      row.items.some(
        (i) =>
          String(i.code ?? "").toLowerCase().includes(t) ||
          String(i.name ?? "").toLowerCase().includes(t),
      )
    );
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
        remaining: +(a.remaining + (r.remaining ?? 0)).toFixed(2),
        remainingCount: a.remainingCount + (r.remaining > 0 ? 1 : 0),
        returnedCount: a.returnedCount + (r.returnedTotal > 0 ? 1 : 0),
        count: a.count + 1,
      };
    },
    { total: 0, returned: 0, net: 0, pieces: 0, piecesNet: 0, voided: 0, voidedCount: 0, exchangeTotal: 0, exchangeCount: 0, remaining: 0, remainingCount: 0, returnedCount: 0, count: 0 },
  );
}
