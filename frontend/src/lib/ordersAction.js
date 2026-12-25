/**
 * The orders workflow («الطلبات») — pure rules, no fetching.
 *
 * The page is a stage queue, not a sales log (that stays in the cashier)
 * and not a KPI dashboard: one connected rail of work stages the server
 * counts and filters by (GET /orders?stage=…, GET /orders/stages),
 * oldest first inside a work stage, and each order opens as a full page
 * inside the page. Money arrives as Decimal strings and is compared in
 * integer cents here — a float must never decide whether COD cash is
 * still owed.
 */

import { centsMoney, moneyCents } from "./money";

// The workflow itself, in the order work moves through the shop. Stage
// labels AND hints live only here (the page once kept a second hint list
// with different wording — one vocabulary, one place). The
// server owns which orders sit in which stage; this list only names
// them. "all" is the archive view and the only stage that may contain a
// counter sale (channel "pos", already handed over and paid at the
// till — by status alone it would ask for preparation forever).
export const ORDER_STAGES = [
  {
    id: "confirm",
    labelAr: "بانتظار التأكيد",
    labelEn: "Awaiting confirmation",
    hintAr: "اتصل أو ابعت واتساب",
    hintEn: "Call or send WhatsApp",
  },
  {
    id: "pick",
    labelAr: "التجهيز والتغليف",
    labelEn: "Picking & packing",
    hintAr: "اجمع القطع من الرف",
    hintEn: "Pick the pieces from the shelf",
  },
  {
    id: "ship",
    labelAr: "جاهز للخروج",
    labelEn: "Ready to leave",
    hintAr: "استلام من الفرع أو مندوب",
    hintEn: "Branch pickup or courier",
  },
  {
    id: "cod",
    labelAr: "بره المحل · COD",
    labelEn: "Out of shop · COD",
    hintAr: "اتحصّل ولسه ما اتورّدش",
    hintEn: "Collected, not yet settled",
  },
  {
    id: "problem",
    labelAr: "مشاكل ومرتجع شحن",
    labelEn: "Problems & shipping returns",
    hintAr: "رفض، عنوان، RTO",
    hintEn: "Refusal, address, RTO",
  },
  {
    id: "all",
    labelAr: "الكل",
    labelEn: "All",
    hintAr: "كل الطلبات، الأحدث أولًا",
    hintEn: "Every order, newest first",
  },
];

export const STAGE_IDS = ORDER_STAGES.map((stage) => stage.id);

/** Queue hint; "all" explains itself against the work stages so its
 * count reconciles (all = open work + counter sales/finished). */
export function stageHint(stage, isAr, workCount, hasCounts) {
  if (stage.id === "all" && hasCounts) {
    return isAr
      ? `كل الطلبات، الأحدث أولًا — منها ${workCount} شغل مفتوح في المراحل، والباقي بيعات كاشير ومنتهية لا تحتاج إجراء`
      : `Every order, newest first — ${workCount} are open work in the stages; the rest are counter sales and finished orders needing no action`;
  }
  return isAr ? stage.hintAr : stage.hintEn;
}

/** Old tab links (?tab=…) land on the nearest stage instead of 404ing. */
const LEGACY_TABS = {
  action: "confirm",
  prepare: "pick",
  ship: "ship",
  cod: "cod",
  all: "all",
};

export function resolveStage(params) {
  const stage = params?.get?.("stage");
  if (STAGE_IDS.includes(stage)) return stage;
  return LEGACY_TABS[params?.get?.("tab")] || "confirm";
}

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

export const CHANNEL_LABELS = {
  pos: ["بيع كاشير", "Cashier sale"],
  whatsapp: ["واتساب", "WhatsApp"],
  instagram: ["إنستجرام", "Instagram"],
  messenger: ["ماسنجر", "Messenger"],
  telegram: ["تيليجرام", "Telegram"],
  webchat: ["محادثة الموقع", "Web chat"],
  website: ["الموقع", "Website"],
  dashboard: ["لوحة التحكم", "Dashboard"],
  draft_cart: ["سلة مسودة", "Draft cart"],
};

export const SHIPMENT_STATUS_LABELS = {
  pending: ["بانتظار الاستلام من شركة الشحن", "Awaiting courier pickup"],
  picked_up: ["استلمته شركة الشحن", "Picked up by courier"],
  in_transit: ["في الطريق إلى العميل", "In transit"],
  delivered: ["تم التسليم", "Delivered"],
  returned: ["عاد إلى المتجر", "Returned to shop"],
  failed: ["تعذر التسليم", "Delivery failed"],
};

/**
 * Every shipment move the server's machine allows from each status.
 * The problem exits (failed / returned) open the problem path —
 * retry with a corrected address, or return-to-shop with a refusal
 * fee; they no longer close the order. Reachable from every
 * pre-delivery state: a courier can refuse the parcel at pickup just
 * as a customer can at the door.
 */
export const FAILURE_REASON_LABELS = {
  refused: ["رفض العميل الاستلام", "Customer refused"],
  address_wrong: ["العنوان غلط أو ناقص", "Wrong or incomplete address"],
  no_answer: ["العميل ما ردش", "Customer did not answer"],
  damaged: ["الطرد تالف", "Parcel damaged"],
  other: ["سبب تاني", "Other reason"],
};

export const SHIPMENT_ACTIONS = {
  pending: ["picked_up", "failed", "returned"],
  picked_up: ["in_transit", "failed", "returned"],
  in_transit: ["delivered", "failed", "returned"],
  delivered: [],
  returned: [],
  failed: [],
};

// Money parsing lives in lib/money.js — one behaviour for orders and the
// homepage (MNT-03). Re-exported here because the page and its tests import
// the workflow rules from this module. Note the one deliberate change:
// a sub-cent amount now rounds half away from zero instead of reading as
// 0; typed input is still capped at two decimals by cappedAmount below.
export { centsMoney, moneyCents };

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

export function isPickup(order) {
  return order?.fulfillment_type === "pickup";
}

/** Cash still to collect from the customer, or collected cash still
 * sitting with the courier. */
export function needsCodAction(order) {
  if (isCounterSale(order)) return false;
  if (!["shipped", "delivered", "completed"].includes(order?.status)) return false;
  return moneyCents(order.remaining) > 0 || moneyCents(order.cod_awaiting_settlement) > 0;
}

/**
 * The next action an order asks for, as a stable code the page labels.
 * Pickup is not shipping: a processing pickup order waits for the
 * customer at the branch, it never gets a manual shipment. Money
 * outranks lifecycle once the parcel is out: a delivered order with
 * courier-held cash needs settlement before it needs completing.
 */
export function nextAction(order) {
  if (isCounterSale(order)) return "none";
  if (
    ["cancelled", "returned"].includes(order?.status) &&
    moneyCents(order?.refund_due) > 0
  ) {
    return "refund_due";
  }
  if (
    ["cancelled", "returned"].includes(order?.status) &&
    moneyCents(order?.cod_awaiting_settlement) > 0
  ) {
    return "settle_cod";
  }
  if (
    order?.status === "shipped" &&
    ["failed", "returned"].includes(order?.latest_shipment_status)
  ) {
    return "shipment_problem";
  }
  const remaining = moneyCents(order?.remaining);
  const awaiting = moneyCents(order?.cod_awaiting_settlement);
  switch (order?.status) {
    case "pending":
      return "confirm";
    case "confirmed":
      return "prepare";
    case "processing":
      return isPickup(order) ? "pickup_handover" : "ship";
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
  pickup_handover: ["تسليم العميل من الفرع", "Hand over at the branch"],
  deliver: ["تم التسليم", "Mark delivered"],
  collect_cod: ["تحصيل عند الاستلام", "Collect COD"],
  settle_cod: ["تسوية نقد المحصّل", "Settle collected cash"],
  complete: ["إتمام الطلب", "Complete order"],
  refund_due: ["رد الفلوس للعميل", "Give the money back"],
  shipment_problem: [
    "إعادة المحاولة أو عودة الطرد للمحل",
    "Retry delivery or return parcel to shop",
  ],
  none: ["لا إجراء مطلوب", "No action needed"],
};

/** Which stage an order most plausibly sits in, for the back button
 * when the detail was opened from search or "all". Display only — the
 * server's stage filter is the truth for the queue itself. */
export function stageForOrder(order) {
  if (isCounterSale(order)) return "all";
  if (
    (order?.channel === null || order?.channel === "") &&
    ["pending", "confirmed", "processing", "shipped", "delivered"].includes(order?.status)
  ) {
    return "problem";
  }
  switch (order?.status) {
    case "pending":
      return "confirm";
    case "confirmed":
      return "pick";
    case "processing":
      return "ship";
    case "shipped":
      if (["failed", "returned"].includes(order?.latest_shipment_status)) {
        return "problem";
      }
      return "cod";
    case "delivered":
      // Out of the shop is the COD stage even when the money is done:
      // the parcel (or its settlement) is still outside.
      return moneyCents(order?.refund_due) > 0 ? "problem" : "cod";
    case "completed":
      if (moneyCents(order?.refund_due) > 0) return "problem";
      return needsCodAction(order) ? "cod" : "all";
    case "returned":
    case "cancelled": {
      // A returned/cancelled order is only a problem while money is
      // still held: courier cash not settled, or a refund still due.
      // Cancelled used to fall to "all" unconditionally, so a paid
      // cancellation's refund vanished from every work stage.
      const moneyHeld =
        moneyCents(order?.cod_awaiting_settlement) > 0 ||
        moneyCents(order?.refund_due) > 0 ||
        moneyCents(order?.refusal_fee_due) > 0 ||
        moneyCents(order?.refundable) > 0;
      return moneyHeld ? "problem" : "all";
    }
    case "refunded":
      return "all";
    default:
      // An open order with no recorded channel is a problem row on the
      // server; the back button must agree.
      if (order?.channel === null || order?.channel === "") return "problem";
      return "all";
  }
}

/** Whole-parcel return-to-shop: goods out with a courier. A delivered
 * order returns through the partial door (all pieces = whole return). */
export function canReturnOrder(order) {
  return !isCounterSale(order) && order?.status === "shipped";
}

/** Partial return / size-colour exchange: goods with the customer. */
export function canPartialReturn(order) {
  return (
    !isCounterSale(order) && ["delivered", "completed"].includes(order?.status)
  );
}

/** Pieces of a line still returnable: ordered minus already returned. */
export function returnableQuantity(item) {
  return Math.max(
    Number(item?.quantity || 0) - Number(item?.returned_quantity || 0),
    0,
  );
}

/** Address correction is pre-shipment — or the retry of a failed parcel. */
export function canEditShipping(order, latestShipment) {
  if (isCounterSale(order) || isPickup(order)) return false;
  if (["pending", "confirmed", "processing"].includes(order?.status)) return true;
  return (
    order?.status === "shipped" &&
    ["failed", "returned"].includes(latestShipment?.status)
  );
}

/** Confirm blockers the server stated (address/deposit), as codes. */
export function confirmBlockers(order) {
  const blockers = order?.gate_blockers || [];
  return blockers.filter((code) => ["address", "deposit"].includes(code));
}

/** Ship blockers the server stated, as codes. */
export function shipBlockers(order) {
  const blockers = order?.gate_blockers || [];
  return blockers.filter((code) =>
    ["address", "deposit", "picking", "reservation"].includes(code),
  );
}

/** Only captured money can be refunded. */
export function isRefundablePayment(payment) {
  return ["captured", "partially_refunded"].includes(payment?.status);
}

/** What of this payment can still go back: amount minus what already
 * was refunded against it (the payments payload's `refunded`). */
export function refundableCents(payment) {
  return Math.max(moneyCents(payment?.amount) - moneyCents(payment?.refunded), 0);
}

/**
 * COD money in its three honest stages, in cents: what was due at the
 * door, what the courier collected, what reached the shop. Collected
 * is not received — the middle stage is the courier's bag.
 */
export function codStages(order) {
  const remaining = Math.max(moneyCents(order?.remaining), 0);
  const awaiting = Math.max(moneyCents(order?.cod_awaiting_settlement), 0);
  const settled = Math.max(moneyCents(order?.cod_settled), 0);
  const refunded = Math.max(moneyCents(order?.cod_refunded), 0);
  return {
    // A refund against COD money puts the amount back into `remaining`
    // server-side, so due must net the refund out or it overstates:
    // 500 due, 500 settled, 100 refunded -> remaining 100, due 500.
    due: Math.max(remaining + awaiting + settled - refunded, 0),
    collected: awaiting + settled,
    settled,
    remaining,
    awaiting,
    refunded,
  };
}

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
 * May this member write orders? FAIL CLOSED: unknown (still loading, or
 * the permission read failed) shows NO action buttons. The old rule
 * treated unknown as a grant, so a flaky /roles/me painted every
 * confirm/cancel/refund button for a read-only account; the server's
 * 403 was the only thing between them and a confused click.
 */
export function mayWriteOrders(access) {
  if (!access || access.unknown) return false;
  return Boolean(access.permissions?.has?.("orders:write"));
}

/**
 * May this member move order money (manual payments, COD
 * collection/settlement, refunds, cancel, return)? Its own grant
 * (`orders:money`, owner/admin/manager by default), separate from the
 * picking pen (`orders:write`). Fail closed like the write gate.
 */
export function mayHandleOrderMoney(access) {
  if (!access || access.unknown) return false;
  return Boolean(access.permissions?.has?.("orders:money"));
}

/** May this member see customer phone/address (`pii:read`)? */
export function mayReadPii(access) {
  if (!access || access.unknown) return false;
  return Boolean(access.permissions?.has?.("pii:read"));
}

/**
 * How long an order has been waiting, in words a person scans:
 * «منذ 40 دقيقة» / «منذ ساعتين» / «منذ 3 أيام». Western digits, like
 * the rest of the shop's numbers. `late` is per stage: an unconfirmed
 * order is late in hours (the customer is waiting on a call), picking
 * and shipping in a day, courier cash in three — one 48h rule called
 * a two-day-old confirmation fine and a two-day COD ride a problem.
 */
export const STAGE_LATE_MINUTES = {
  confirm: 4 * 60,
  pick: 24 * 60,
  ship: 24 * 60,
  cod: 72 * 60,
  problem: 24 * 60,
  all: 48 * 60,
};
export function ageInfo(iso, isAr, now = new Date(), stageId = "all") {
  const then = iso ? new Date(iso).getTime() : NaN;
  if (Number.isNaN(then)) return { text: "", late: false };
  const minutes = Math.max(0, Math.floor((now.getTime() - then) / 60000));
  const late = minutes >= (STAGE_LATE_MINUTES[stageId] ?? STAGE_LATE_MINUTES.all);
  if (!isAr) {
    if (minutes < 1) return { text: "just now", late };
    if (minutes < 60) return { text: `${minutes} min ago`, late };
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return { text: hours === 1 ? "1 hour ago" : `${hours} hours ago`, late };
    const days = Math.floor(hours / 24);
    return { text: days === 1 ? "1 day ago" : `${days} days ago`, late };
  }
  if (minutes < 1) return { text: "الآن", late };
  if (minutes < 60) {
    return { text: minutes === 1 ? "منذ دقيقة" : minutes === 2 ? "منذ دقيقتين" : `منذ ${minutes} دقيقة`, late };
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return {
      text: hours === 1 ? "منذ ساعة" : hours === 2 ? "منذ ساعتين" : `منذ ${hours} ساعات`,
      late,
    };
  }
  const days = Math.floor(hours / 24);
  return {
    text: days === 1 ? "منذ يوم" : days === 2 ? "منذ يومين" : `منذ ${days} أيام`,
    late,
  };
}

/** «24 ديسمبر 2026» — Arabic month name, Cairo day boundary. */
export function formatOrderDate(iso, isAr) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(isAr ? "ar-EG-u-nu-latn" : "en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Africa/Cairo",
  }).format(date);
}

export function formatOrderTime(iso, isAr) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(isAr ? "ar-EG-u-nu-latn" : "en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Africa/Cairo",
  }).format(date);
}

const SIZE_TOKEN = /^(XS|S|M|L|XL|XXL|XXXL|2XL|3XL|\d{2,3})$/i;

/**
 * Split an item title into the garment and its variant («عباية سودا ·
 * أسود · L» -> name + «أسود · L») so size/colour read at picking
 * distance. Titles without a separator fall back to a size token in
 * the SKU; nothing is invented when neither carries a variant.
 */
export function parseItemVariant(item) {
  const title = String(item?.title || "").trim();
  const parts = title.split("·").map((part) => part.trim()).filter(Boolean);
  if (parts.length > 1) {
    return { name: parts[0], variant: parts.slice(1).join(" · ") };
  }
  const skuParts = String(item?.sku || "").split(/[-_/ ]+/).filter(Boolean);
  const size = skuParts.find((part) => SIZE_TOKEN.test(part));
  return { name: title, variant: size ? size.toUpperCase() : "" };
}

const ADDRESS_FIELDS = [
  ["name", "الاسم", "Name"],
  ["phone", "الهاتف", "Phone"],
  ["governorate", "المحافظة", "Governorate"],
  ["city", "المدينة", "City"],
  ["area", "المنطقة", "Area"],
  ["district", "الحي", "District"],
  ["address", "العنوان", "Address"],
  ["address_line", "العنوان", "Address"],
  ["street", "الشارع", "Street"],
  ["building", "العمارة", "Building"],
  ["floor", "الدور", "Floor"],
  ["apartment", "الشقة", "Apartment"],
  ["landmark", "علامة مميزة", "Landmark"],
  ["notes", "ملاحظات", "Notes"],
  ["note", "ملاحظة", "Note"],
];

/**
 * Shipping address as labelled fields in a stable order — never raw
 * Object.values glued together. Unknown string keys keep their key as
 * the label so nothing the customer wrote silently disappears.
 */
export function addressFields(address, isAr) {
  if (!address || typeof address !== "object") return [];
  const known = new Map(ADDRESS_FIELDS.map(([key, ar, en]) => [key, isAr ? ar : en]));
  const rows = [];
  const seen = new Set();
  for (const [key] of ADDRESS_FIELDS) {
    const value = address[key];
    if (typeof value === "string" && value.trim() && !seen.has(key)) {
      rows.push({ key, label: known.get(key), value: value.trim() });
      seen.add(key);
    }
  }
  for (const [key, value] of Object.entries(address)) {
    if (seen.has(key) || known.has(key)) continue;
    if (typeof value === "string" && value.trim()) {
      rows.push({ key, label: key, value: value.trim() });
    } else if (typeof value === "number") {
      rows.push({ key, label: key, value: String(value) });
    }
  }
  return rows;
}

/** One-line place for a queue row: pickup point, else city/governorate
 * when the row carries an address, else the fulfilment itself. */
export function placeLabel(order, isAr) {
  if (isCounterSale(order)) return isAr ? "في المحل" : "In shop";
  if (isPickup(order)) {
    return order.pickup_point_name || (isAr ? "استلام من الفرع" : "Branch pickup");
  }
  const address = order?.shipping_address;
  const place =
    order?.city ||
    order?.governorate ||
    (address && typeof address === "object" ? address.city || address.governorate : null);
  if (place) return place;
  return isAr ? "توصيل" : "Delivery";
}

function csvCell(value) {
  let text = String(value ?? "");
  // Formula injection: a customer name starting with = + - @ (or a tab)
  // must open as text in a spreadsheet, never as a formula.
  // Leading whitespace is trimmed by spreadsheets first: " =2+5" is a formula.
  if (/^[=+\-@|]/.test(text.trimStart())) text = `'${text}`;
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/**
 * One-line items summary for a queue row. The API sends an array of
 * {title, sku, quantity}; a legacy string passes through unchanged.
 */
export function itemsSummaryText(summary) {
  if (typeof summary === "string") return summary;
  if (!Array.isArray(summary)) return "";
  return summary
    .map((item) => {
      const title = String(item?.title || item?.sku || "").trim();
      if (!title) return "";
      // Size/colour are the choice being picked; newer titles embed
      // them, legacy snapshots do not — append only what is missing.
      const choice = [item?.color, item?.size]
        .map((part) => String(part || "").trim())
        .filter((part) => part && !title.includes(part))
        .join(" / ");
      const named = choice ? `${title} - ${choice}` : title;
      return Number(item?.quantity) > 1 ? `${named} ×${item.quantity}` : named;
    })
    .filter(Boolean)
    .join("، ");
}

/**
 * CSV of exactly the rows handed in — the loaded queue, labelled as
 * such by the caller. The page never exports rows it has not loaded
 * and claims they are the whole stage.
 */
export function queueCsv(rows, isAr) {
  const header = isAr
    ? ["رقم الطلب", "العميل", "الهاتف", "الحالة", "القناة", "الاستلام", "المدينة", "المحافظة", "القطع", "الأصناف (مقاس/لون)", "الإجمالي", "وصل المحل", "المتبقي", "استرداد مستحق", "COD بانتظار التسوية", "العملة", "تاريخ الإنشاء"]
    : ["Order", "Customer", "Phone", "Status", "Channel", "Fulfilment", "City", "Governorate", "Pieces", "Items (size/colour)", "Total", "Received in shop", "Remaining", "Refund due", "COD awaiting settlement", "Currency", "Created"];
  const lines = [header.map(csvCell).join(",")];
  for (const row of rows || []) {
    lines.push(
      [
        row.number,
        row.customer_name || "",
        row.customer_phone || "",
        STATUS_LABELS[row.status]?.[isAr ? 0 : 1] || row.status || "",
        CHANNEL_LABELS[row.channel]?.[isAr ? 0 : 1] || row.channel || "",
        isCounterSale(row)
          ? isAr
            ? "بيع كاشير"
            : "Cashier sale"
          : isPickup(row)
            ? isAr
              ? "استلام من الفرع"
              : "Pickup"
            : isAr
              ? "توصيل"
              : "Delivery",
        row.city || "",
        row.governorate || "",
        row.pieces_count ?? "",
        itemsSummaryText(row.items_summary),
        row.grand_total ?? "",
        row.received_in_shop ?? "",
        row.remaining ?? "",
        row.refund_due ?? "",
        row.cod_awaiting_settlement ?? "",
        row.currency || "",
        row.created_at || "",
      ]
        .map(csvCell)
        .join(","),
    );
  }
  return lines.join("\n");
}

const ERROR_HEADLINES = {
  conflict: [
    "الطلب اتغيّر من حد تاني قبل ما الإجراء يتنفذ. راجع حالته الحالية وحاول تاني.",
    "The order changed under you before this ran. Check its current state and retry.",
  ],
  validation_error: [
    "البيانات المدخلة مش مقبولة. راجعها وحاول تاني.",
    "The entered data was not accepted. Review it and retry.",
  ],
  permission_denied: [
    "حسابك مالوش صلاحية تنفيذ الإجراء ده.",
    "Your account does not have permission for this action.",
  ],
  not_found: ["الطلب مش موجود أو اتحذف.", "The order does not exist or was removed."],
  insufficient_stock: [
    "المخزون مش كفاية لتنفيذ الإجراء ده.",
    "Stock is not sufficient for this action.",
  ],
  network: [
    "تعذّر الوصول إلى الخادم. اتأكد من الاتصال وحاول تاني.",
    "Could not reach the server. Check the connection and retry.",
  ],
  timeout: [
    "الخادم أخد وقت طويل في الرد. حاول تاني.",
    "The server took too long to answer. Retry.",
  ],
  rate_limit_exceeded: [
    "طلبات كتير في وقت قصير. استنى لحظة وحاول تاني.",
    "Too many requests in a short time. Wait a moment and retry.",
  ],
};

/**
 * An API failure as a localized headline plus the server's own words
 * as secondary detail. Backend messages are English; in the Arabic UI
 * they must never be the only text a staff member reads. The error
 * code (api.js ApiError.code) picks the headline when one is known.
 */
export function describeError(error, isAr, fallbackAr, fallbackEn) {
  const message = typeof error?.message === "string" ? error.message.trim() : "";
  const mapped = ERROR_HEADLINES[error?.code];
  if (mapped) {
    const headline = isAr ? mapped[0] : mapped[1];
    return { headline, detail: message && message !== headline ? message : null };
  }
  if (!message) return { headline: isAr ? fallbackAr : fallbackEn, detail: null };
  const messageIsArabic = /[؀-ۿ]/.test(message);
  if (isAr && !messageIsArabic) {
    return { headline: fallbackAr, detail: message };
  }
  return { headline: message, detail: null };
}

/**
 * The customer message for this order's moment, as a preview the staff
 * member copies or sends from the conversation themselves. Nothing
 * here sends: no auto-send is a product rule, not a missing feature.
 */
export function messagePreview(order, isAr, moneyText = "") {
  const name = order?.customer_name ? ` ${order.customer_name}` : "";
  const number = order?.number || "";
  const due = moneyCents(order?.remaining) > 0 && moneyText ? moneyText : "";
  if (!isAr) {
    switch (order?.status) {
      case "pending":
        return `Hello${name}, we received your order ${number}. Could you confirm the size, colour and address so we can prepare it?`;
      case "confirmed":
      case "processing":
        return isPickup(order)
          ? `Hello${name}, your order ${number} is being prepared for branch pickup.${due ? ` Amount due at pickup: ${due}.` : ""}`
          : `Hello${name}, your order ${number} is being prepared.${due ? ` Amount due on delivery: ${due}.` : ""}`;
      case "shipped":
        return `Hello${name}, your order ${number} is on its way.${due ? ` Please have ${due} ready for the courier.` : ""}`;
      case "delivered":
        return `Hello${name}, your order ${number} was delivered. We hope it fits well — tell us if you need an exchange.`;
      default:
        return `Hello${name}, about your order ${number}:`;
    }
  }
  switch (order?.status) {
    case "pending":
      return `أهلًا${name}، وصلنا طلبك ${number}. ممكن تأكد المقاس واللون والعنوان عشان نجهّزه؟`;
    case "confirmed":
    case "processing":
      return isPickup(order)
        ? `أهلًا${name}، طلبك ${number} بيتم تجهيزه للاستلام من الفرع.${due ? ` المبلغ عند الاستلام: ${due}.` : ""}`
        : `أهلًا${name}، طلبك ${number} بيتم تجهيزه.${due ? ` المبلغ عند التسليم: ${due}.` : ""}`;
    case "shipped":
      return `أهلًا${name}، طلبك ${number} خرج للتوصيل.${due ? ` جهّز ${due} للمندوب من فضلك.` : ""}`;
    case "delivered":
      return `أهلًا${name}، طلبك ${number} وصل. يا رب المقاس يكون مظبوط — لو محتاج تبديل قولنا.`;
    default:
      return `أهلًا${name}، بخصوص طلبك ${number}:`;
  }
}

/** Machine notes the server writes into status history, in the reader's
 * language. Unknown notes (a human typed them) pass through untouched. */
const HISTORY_NOTES = {
  "sale recorded": ["اتسجلت البيعة", "Sale recorded"],
  "payment reconciled": ["اتسوت الدفعة", "Payment reconciled"],
  "fully refunded": ["استُرد بالكامل", "Fully refunded"],
  "fully refunded at the till": ["استُرد بالكامل عند الكاشير", "Fully refunded at the till"],
  "carrier delivery confirmed": ["شركة الشحن أكدت التسليم", "Carrier delivery confirmed"],
};

export function localizeHistoryNote(note, isAr) {
  const text = String(note || "").trim();
  if (!text) return "";
  const paid = /^paid via ([a-z_]+)$/.exec(text);
  if (paid) {
    const method = PAYMENT_METHOD_LABELS[paid[1]];
    if (method) return isAr ? `دفع ${method[0]}` : `Paid via ${method[1].toLowerCase()}`;
    return isAr ? "دفع مسجل" : text;
  }
  const known = HISTORY_NOTES[text];
  if (known) return isAr ? known[0] : known[1];
  return text;
}

/**
 * An idempotency key bound to the CONTENT it was minted for.
 *
 * The return/exchange form kept one key across a failed submit so a
 * retry of the SAME request replays instead of double-restocking.
 * But if staff then edited the lines/mode/shipping, the old key went
 * out with new content and the server answered the old record as
 * success for a return that never happened. The stored pair is
 * {key, signature}: same signature reuses the key (a true retry),
 * any edit mints a fresh one. The server enforces the same binding
 * and conflicts on a mismatched reuse.
 */
export function contentBoundKey(stored, signature, mint) {
  if (stored && stored.signature === signature && stored.key) return stored;
  return { key: mint(), signature };
}
