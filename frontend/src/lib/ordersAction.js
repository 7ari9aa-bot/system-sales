/**
 * The orders action queue («يحتاج إجراء») — pure rules, no fetching.
 *
 * The page is a work queue, not a sales log (that stays in the cashier):
 * each tab is a set of lifecycle steps the server filters by, oldest
 * first, and each row says the one next action its status and money
 * position imply. Money arrives as Decimal strings (§47) and is compared
 * in integer cents here — a float must never decide whether COD cash is
 * still owed.
 */

// A counter sale is an order too (channel "pos"), already handed over
// and paid for at the till; it ends "confirmed", which by status alone
// reads as "prepare this" forever. Every work tab therefore asks the
// server to leave the pos channel out of the page itself — filtering a
// fetched page here would let a page of counter sales hide the online
// order behind them. The sales log in the cashier is where counter
// sales live; the "all" tab below still shows them, labelled.
const WORK_TAB_EXCLUDE_CHANNELS = ["pos"];

export const ORDER_TABS = [
  {
    id: "action",
    labelAr: "يحتاج إجراء",
    labelEn: "Needs action",
    statuses: ["pending", "confirmed", "processing", "shipped", "delivered", "completed"],
    actionOnly: true,
    excludeChannels: WORK_TAB_EXCLUDE_CHANNELS,
  },
  {
    id: "prepare",
    labelAr: "التأكيد والتجهيز",
    labelEn: "Confirm & prepare",
    statuses: ["pending", "confirmed", "processing"],
    excludeChannels: WORK_TAB_EXCLUDE_CHANNELS,
  },
  {
    id: "ship",
    labelAr: "الشحن والتسليم",
    labelEn: "Shipping & delivery",
    statuses: ["shipped"],
    excludeChannels: WORK_TAB_EXCLUDE_CHANNELS,
  },
  {
    id: "cod",
    labelAr: "تحصيل عند الاستلام",
    labelEn: "Cash on delivery",
    statuses: ["shipped", "delivered", "completed"],
    codOnly: true,
    excludeChannels: WORK_TAB_EXCLUDE_CHANNELS,
  },
  {
    id: "all",
    labelAr: "الكل",
    labelEn: "All",
    statuses: [
      "pending",
      "confirmed",
      "processing",
      "shipped",
      "delivered",
      "completed",
      "cancelled",
      "returned",
      "refunded",
    ],
  },
];

export const STATUS_LABELS = {
  pending: ["بانتظار التأكيد", "Pending confirmation"],
  confirmed: ["مؤكد", "Confirmed"],
  processing: ["قيد التجهيز", "Preparing"],
  shipped: ["تم الشحن", "Shipped"],
  delivered: ["تم التسليم", "Delivered"],
  completed: ["مكتمل", "Completed"],
  cancelled: ["ملغي", "Cancelled"],
  returned: ["مرتجع", "Returned"],
  refunded: ["مسترد", "Refunded"],
};

/** Only the counter sale needs naming on this page: every other row is
 * here precisely because it still needs work. */
export const CHANNEL_LABELS = {
  pos: ["بيع كاشير", "Cashier sale"],
};

export const SHIPMENT_STATUS_LABELS = {
  pending: ["بانتظار الاستلام من شركة الشحن", "Awaiting courier pickup"],
  picked_up: ["استلمته شركة الشحن", "Picked up by courier"],
  in_transit: ["في الطريق إلى العميل", "In transit"],
  delivered: ["تم التسليم", "Delivered"],
  returned: ["عاد إلى المتجر", "Returned to shop"],
  failed: ["تعذر التسليم", "Delivery failed"],
};

/** The one next shipment step the server's machine allows, or null. */
export const NEXT_SHIPMENT_STATUS = {
  pending: "picked_up",
  picked_up: "in_transit",
  in_transit: "delivered",
};

/** Decimal string -> integer cents. Invalid input is 0, never NaN money. */
export function moneyCents(value) {
  const text = String(value ?? "").trim();
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(text);
  if (!match) return 0;
  const cents = Number(match[2]) * 100 + Number((match[3] || "").padEnd(2, "0"));
  return match[1] === "-" ? -cents : cents;
}

/** Integer cents -> the Decimal string the API expects. */
export function centsMoney(cents) {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(Math.trunc(cents));
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/**
 * Validate a typed amount against a cap, in cents. Returns the Decimal
 * string to send, or null when the amount is empty, malformed, not
 * positive, or above the cap — the server refuses those too, but the
 * staff member should learn it before the round trip, in words.
 */
export function cappedAmount(input, capCents) {
  const text = String(input ?? "").trim();
  if (!/^\d+(?:\.\d{1,2})?$/.test(text)) return null;
  const cents = moneyCents(text);
  if (cents <= 0 || cents > capCents) return null;
  return centsMoney(cents);
}

/** A completed counter sale: goods handed over at the till, money (or
 * the customer-account debt) settled there. It never needs queue work,
 * whatever its status says. */
export function isCounterSale(order) {
  return order?.channel === "pos";
}

/** Does this row belong on the COD tab? Cash still to collect from the
 * customer, or collected cash still sitting with the courier. */
export function needsCodAction(order) {
  if (isCounterSale(order)) return false;
  if (!["shipped", "delivered", "completed"].includes(order?.status)) return false;
  return moneyCents(order.remaining) > 0 || moneyCents(order.cod_awaiting_settlement) > 0;
}

/**
 * The next action a row asks for, as a stable code the page labels.
 * Money outranks lifecycle once the parcel is out: a delivered order
 * with courier-held cash needs settlement before it needs completing.
 */
export function nextAction(order) {
  if (isCounterSale(order)) return "none";
  const remaining = moneyCents(order?.remaining);
  const awaiting = moneyCents(order?.cod_awaiting_settlement);
  switch (order?.status) {
    case "pending":
      return "confirm";
    case "confirmed":
      return "prepare";
    case "processing":
      return "ship";
    case "shipped":
      return remaining > 0 ? "collect_cod" : "deliver";
    case "delivered":
      if (awaiting > 0) return "settle_cod";
      if (remaining > 0) return "collect_cod";
      return "complete";
    case "completed":
      if (awaiting > 0) return "settle_cod";
      if (remaining > 0) return "collect_cod";
      return "none";
    default:
      return "none";
  }
}

export const ACTION_LABELS = {
  confirm: ["تأكيد الطلب", "Confirm order"],
  prepare: ["بدء التجهيز", "Start preparing"],
  ship: ["تسجيل شحنة يدوية", "Record manual shipment"],
  deliver: ["متابعة التسليم", "Track delivery"],
  collect_cod: ["تحصيل عند الاستلام", "Collect COD"],
  settle_cod: ["تسوية نقد المحصّل", "Settle collected cash"],
  complete: ["إتمام الطلب", "Complete order"],
  none: ["لا إجراء مطلوب", "No action needed"],
};

/** Payment method labels for the ledger (the server's closed vocabulary). */
export const PAYMENT_METHOD_LABELS = {
  cash: ["نقدًا", "Cash"],
  card: ["بطاقة", "Card"],
  wallet: ["محفظة", "Wallet"],
  bank_transfer: ["تحويل بنكي", "Bank transfer"],
  cod: ["الدفع عند الاستلام", "Cash on delivery"],
  manual: ["دفع يدوي", "Manual payment"],
};

export const PAYMENT_STATUS_LABELS = {
  pending: ["بانتظار الدفع", "Awaiting payment"],
  authorized: ["حُصّل وبانتظار التسوية", "Collected, awaiting settlement"],
  captured: ["مستلم في المتجر", "Received by shop"],
  failed: ["فشل", "Failed"],
  unknown: ["غير مؤكد", "Unconfirmed"],
  refunded: ["مسترد", "Refunded"],
  partially_refunded: ["مسترد جزئيًا", "Partially refunded"],
};

/**
 * May this member write orders? The same courtesy rule the cashier uses:
 * unknown (still loading, or the read failed) is not denial — the
 * server's 403 is the rule, hiding a control is only courtesy.
 */
export function mayWriteOrders(access) {
  if (!access || access.unknown) return true;
  return Boolean(access.permissions?.has?.("orders:write"));
}

/**
 * Status-history notes: the server writes a closed set of English
 * machine notes (orders/service.py, returns.py) into the same column
 * staff free text lands in. Map ONLY exact machine notes — including
 * `paid via <method>` for the server's closed payment-method
 * vocabulary — and return anything else verbatim, so a note a person
 * wrote is never translated, truncated, or given a meaning it did
 * not have. Unknown methods stay raw for the same reason.
 */
const HISTORY_NOTE_LABELS = {
  "sale recorded": ["تم تسجيل البيعة", "Sale recorded"],
  "payment reconciled": ["تمت مطابقة الدفع", "Payment reconciled"],
  "fully refunded": ["استُرد بالكامل", "Fully refunded"],
  "fully refunded at the till": ["استُرد بالكامل عند الكاشير", "Fully refunded at the till"],
  "shipment recorded": ["تم تسجيل الشحنة", "Shipment recorded"],
  "carrier delivery confirmed": ["أكدت شركة الشحن التسليم", "Carrier delivery confirmed"],
  "return compensation: the process failed": [
    "تعويض الإرجاع: فشلت العملية",
    "Return compensation: the process failed",
  ],
};

const RETURN_REASON_LABELS = {
  customer_return: ["إرجاع من العميل", "Customer return"],
  delivery_failed: ["تعذر التسليم", "Delivery failed"],
};

export function historyNoteLabel(note, isAr) {
  if (!note) return null;
  const text = String(note);
  const paid = /^paid via ([a-z_]+)$/.exec(text);
  if (paid && PAYMENT_METHOD_LABELS[paid[1]]) {
    const method = PAYMENT_METHOD_LABELS[paid[1]][isAr ? 0 : 1];
    return isAr ? `تم الدفع — ${method}` : `Paid — ${method}`;
  }
  const returned = /^returned \(([a-z_]+)\)$/.exec(text);
  if (returned && RETURN_REASON_LABELS[returned[1]]) {
    const reason = RETURN_REASON_LABELS[returned[1]][isAr ? 0 : 1];
    return isAr ? `أُرجع — ${reason}` : `Returned — ${reason}`;
  }
  const pair = HISTORY_NOTE_LABELS[text];
  return pair ? pair[isAr ? 0 : 1] : text;
}
