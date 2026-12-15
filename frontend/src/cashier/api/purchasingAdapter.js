/**
 * Pure helpers for the purchasing screens (suppliers, purchase orders, supplier returns).
 *
 * What the old mock screens got wrong, and this layer fixes:
 *  - ONE status mixed two different facts ("received" meant "fully paid"). Receiving the goods and paying for
 *    them are separate: the shop usually receives first and pays later. Here the receipt state
 *    (draft / received / cancelled) and the payment state (unpaid / partial / paid) are shown apart.
 *  - money was summed with floats and toFixed(2). Everything here goes through the integer-cent helpers.
 *
 * The backend rules this mirrors (backend/app/modules/purchasing): a quantity is a whole number > 0 ("1e3" is
 * refused), a unit cost has at most 2 decimals (0 is allowed: a free line), a variant appears once per document,
 * a cash payment needs an open shift, a payment cannot exceed what is still owed.
 */
import { isWireMoney, mulMoney, sumMoney, toMinor, toWire } from "./money";
import { foldedIncludes } from "@/cashier/lib/searchText";
import { sizeRank } from "@/cashier/lib/variantPicker";

export const PAYMENT_METHODS = ["cash", "card", "wallet", "bank_transfer"];
export const RETURN_SETTLEMENTS = ["credit", "cash", "replace"];

export const RECEIPT_LABEL = {
  draft: "مسودة",
  approved: "طلب من مورد",
  sent: "طلب من مورد",
  partially_received: "استلام جزئي",
  received: "مستلمة",
  cancelled: "ملغاة",
};
export const PAYMENT_LABEL = { unpaid: "غير مدفوعة", partial: "مدفوعة جزئيًا", paid: "مدفوعة بالكامل" };
export const RETURN_STATUS_LABEL = { review: "بانتظار المورد", accepted: "مقبول", rejected: "مرفوض" };
export const SETTLEMENT_LABEL = { credit: "خصم من الحساب", cash: "استرداد نقدي", replace: "استبدال" };

const WHOLE = /^\d+(\.0+)?$/;

/** A quantity typed by a person -> a positive integer, or null. "1e3", "2.5", "-1", "" are all refused. */
export function parseQuantity(raw) {
  const latin = String(raw ?? "")
    .trim()
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)));
  if (!WHOLE.test(latin)) return null;
  const n = Number(latin);
  return Number.isSafeInteger(n) && n > 0 && n <= 1_000_000 ? n : null;
}

/** A cost typed by a person -> wire text with 2 places, or null. Unlike a payment, ZERO is a valid cost. */
export function parseCost(raw) {
  if (raw === null || raw === undefined) return null;
  const latin = String(raw)
    .trim()
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)))
    .replace("٫", ".")
    .replace(",", ".");
  return isWireMoney(latin) ? toWire(latin) : null;
}

/** A payment amount: like a cost but strictly positive. */
export function parsePayment(raw) {
  const wire = parseCost(raw);
  return wire && toMinor(wire) > 0 ? wire : null;
}

/** Line total in exact cents: "12.50" x 3 = "37.50". */
export const lineTotal = (qty, unitCost) => mulMoney(unitCost, qty);

/** Add a line, or merge into an existing one for the same variant (the backend refuses a duplicate variant). */
export function addLine(lines, { variantId, label, qty, unitCost }) {
  const q = parseQuantity(qty);
  if (!q) return { ok: false, error: "الكمية لازم تكون رقمًا صحيحًا أكبر من صفر" };
  const cost = parseCost(unitCost);
  if (!cost) return { ok: false, error: "سعر الشراء لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
  if (!variantId) return { ok: false, error: "اختر الصنف" };
  const at = lines.findIndex((l) => l.variantId === variantId);
  if (at >= 0) {
    const merged = lines[at].qty + q;
    // Same variant bought twice at two prices cannot share one line: keep it honest instead of averaging silently.
    if (toMinor(lines[at].unitCost) !== toMinor(cost)) {
      return { ok: false, error: "هذا الصنف مضاف بسعر مختلف. عدّل البند الموجود بدل إضافته مرتين" };
    }
    if (merged > 1_000_000) return { ok: false, error: "الكمية كبيرة جدًا" };
    const next = [...lines];
    next[at] = { ...lines[at], qty: merged, total: lineTotal(merged, cost) };
    return { ok: true, lines: next };
  }
  return { ok: true, lines: [...lines, { variantId, label, qty: q, unitCost: cost, total: lineTotal(q, cost) }] };
}

export const linesTotal = (lines) => sumMoney(lines.map((l) => l.total));
export const piecesOf = (lines) => lines.reduce((s, l) => s + l.qty, 0);

/**
 * Validate a new purchase order / goods arrival. { ok, payload } | { ok:false, error }.
 *
 * «وصلت بضاعة» names a supplier three ways, all optional: an existing one
 * (`supplierId`), a quick name typed at receiving time (`supplierName`,
 * found-or-created by the server in the same transaction), or nobody — the
 * stock and cost are recorded and no payable is invented. The warehouse is
 * EXPLICIT: goods land somewhere named on the screen, never in a silent
 * server default the owner cannot see or change.
 */
export function buildPurchaseOrder(form) {
  const supplierName = String(form.supplierName ?? "").trim();
  if (form.supplierId && supplierName) return { ok: false, error: "سمِّ المورد مرة واحدة: اختره من القائمة أو اكتب اسمه، مش الاتنين" };
  if (supplierName.length > 255) return { ok: false, error: "اسم المورد أطول من 255 حرفًا" };
  if (!form.warehouseId) return { ok: false, error: "اختر المخزن اللي هتدخل فيه البضاعة" };
  if (!form.lines?.length) return { ok: false, error: "أضف بندًا واحدًا على الأقل قبل الحفظ" };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(form.date ?? ""))) return { ok: false, error: "اختر تاريخ الفاتورة" };
  const note = String(form.note ?? "").trim();
  if (note.length > 255) return { ok: false, error: "الملاحظة أطول من 255 حرفًا" };
  return {
    ok: true,
    payload: {
      ...(form.supplierId ? { supplier_id: form.supplierId } : {}),
      ...(supplierName ? { supplier_name: supplierName } : {}),
      order_date: form.date,
      // receive_now=true is «وصلت بضاعة» (stock moves now); false is the
      // draft / «طلبت من مورد» document that moves nothing until confirmed.
      receive_now: form.receiveNow !== false,
      warehouse_id: form.warehouseId,
      ...(note ? { note } : {}),
      lines: form.lines.map((l) => ({ variant_id: l.variantId, quantity: String(l.qty), unit_cost: l.unitCost })),
    },
  };
}

/**
 * The colour × size matrix of one model, for receiving: rows are colours,
 * columns are sizes in shop order, each cell is the variant (or null where
 * the model has no such combination — that cell is not orderable).
 */
export function receivingMatrix(variants = []) {
  // «أحمر» و« أحمر » و«Red»/«red» صف واحد في المصفوفة، مش صفين لنفس اللون:
  // أول صورة للاسم هي المعروضة، والمقارنة من غير مسافات زايدة ولا حالة أحرف.
  const norm = (value) => String(value ?? "").trim().replace(/\s+/g, " ");
  const key = (value) => norm(value).toLowerCase();
  const dedup = (values) => {
    const seen = new Map();
    for (const value of values) {
      const k = key(value);
      if (!seen.has(k)) seen.set(k, norm(value));
    }
    return [...seen.values()];
  };
  const colours = dedup(variants.map((v) => v.color));
  const sizes = dedup(variants.map((v) => v.size)).sort((a, b) => {
    const [ra, rb] = [sizeRank(a), sizeRank(b)];
    return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
  });
  const cell = (colour, size) =>
    variants.find((v) => key(v.color) === key(colour) && key(v.size) === key(size)) ?? null;
  return { colours, sizes, cell };
}

/**
 * Matrix quantities -> purchase lines at ONE unit cost for the piece.
 * `quantities` maps variantId -> typed quantity; empty/zero cells are
 * simply not arriving. A typed non-whole or negative quantity is refused
 * by name, never silently dropped or rounded.
 */
export function matrixLines(variants = [], quantities = {}, unitCost) {
  const cost = parseCost(unitCost);
  if (!cost) return { ok: false, error: "اكتب سعر شراء القطعة (رقم بحد أقصى خانتين عشريتين، والصفر مسموح)" };
  let lines = [];
  for (const v of variants) {
    const raw = String(quantities[v.id] ?? "").trim();
    // صفر بأي صورة («0»/«0.0»/«٠٠») معناه القطعة دي مش واصلة، مش خطأ كمية.
    if (!raw || /^0+(\.0+)?$/.test(raw.replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d))))) continue;
    const label = [v.productName, v.color, v.size, v.third].filter(Boolean).join(" · ");
    const r = addLine(lines, { variantId: v.id, label, qty: raw, unitCost: cost });
    if (!r.ok) return { ok: false, error: `${label}: ${r.error}` };
    lines = r.lines;
  }
  if (!lines.length) return { ok: false, error: "اكتب كمية واحدة على الأقل في المصفوفة" };
  return { ok: true, lines };
}

/**
 * A partial receipt against an open order («طلبت من مورد» ثم وصل جزء):
 * per order line, how many arrived good and how many arrived damaged.
 * Damaged (`reject`) units close that part of the order without entering
 * stock or the payable; what is neither stays open for the next delivery.
 * Entries: [{ lineId, variantId, remaining, good, damaged, unitCost }].
 */
export function buildGoodsReceipt(entries = []) {
  const lines = [];
  for (const e of entries) {
    const good = String(e.good ?? "").trim();
    const damaged = String(e.damaged ?? "").trim();
    const goodQty = good && good !== "0" ? parseQuantity(good) : 0;
    const damagedQty = damaged && damaged !== "0" ? parseQuantity(damaged) : 0;
    if (good && good !== "0" && !goodQty) return { ok: false, error: "الكمية السليمة لازم تكون رقمًا صحيحًا أكبر من صفر" };
    if (damaged && damaged !== "0" && !damagedQty) return { ok: false, error: "الكمية التالفة لازم تكون رقمًا صحيحًا أكبر من صفر" };
    if (!goodQty && !damagedQty) continue;
    const remaining = Number(e.remaining) || 0;
    if (goodQty + damagedQty > remaining) {
      return { ok: false, error: `المستلم (${goodQty + damagedQty}) أكبر من المتبقي على البند (${remaining})` };
    }
    const cost = parseCost(e.unitCost);
    if (!cost) return { ok: false, error: "سعر الشراء لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
    if (goodQty) {
      lines.push({ purchase_order_line_id: e.lineId, variant_id: e.variantId, quantity: goodQty, unit_cost: cost, condition: "good" });
    }
    if (damagedQty) {
      lines.push({ purchase_order_line_id: e.lineId, variant_id: e.variantId, quantity: damagedQty, unit_cost: cost, condition: "reject" });
    }
  }
  if (!lines.length) return { ok: false, error: "اكتب الكمية اللي وصلت فعلًا (سليم أو تالف) في بند واحد على الأقل" };
  return { ok: true, payload: { lines } };
}

/** Validate a payment to a supplier. `owed` is the order's remaining balance (wire text) or null. */
export function buildPayment(form, { owed = null, sessionId = null } = {}) {
  if (!form.supplierId) return { ok: false, error: "اختر المورد" };
  const amount = parsePayment(form.amount);
  if (!amount) return { ok: false, error: "المبلغ لازم يكون رقمًا أكبر من صفر وبحد أقصى خانتين عشريتين" };
  if (!PAYMENT_METHODS.includes(form.method)) return { ok: false, error: "اختر طريقة الدفع" };
  if (owed !== null && toMinor(amount) > toMinor(owed)) {
    return { ok: false, error: `المبلغ أكبر من المتبقي على الفاتورة (${owed})` };
  }
  const note = String(form.note ?? "").trim();
  // Cash handed to a supplier out of the till must leave the drawer ledger in the same
  // transaction, or the close reports a shortage equal to the payment. Only CASH touches a
  // drawer (the backend refuses a card or transfer against a shift), and a drawer payment needs
  // the OPEN shift.
  const fromDrawer = Boolean(form.fromDrawer) && form.method === "cash";
  if (fromDrawer && !sessionId) {
    return { ok: false, error: "لا توجد وردية مفتوحة تُحتسب عليها: افتح الوردية أو سجّل الدفعة من خارج الدرج" };
  }
  return {
    ok: true,
    payload: {
      supplier_id: form.supplierId,
      amount,
      method: form.method,
      ...(form.orderId ? { purchase_order_id: form.orderId } : {}),
      // Sent ONLY for cash out of this drawer; anything else is a record with no shift.
      ...(fromDrawer ? { session_id: sessionId } : {}),
      ...(note ? { note } : {}),
    },
  };
}

/** Validate a supplier return. Without an order the price must be typed; with one the order's price is used. */
export function buildReturn(form, { sessionId = null } = {}) {
  if (!form.supplierId) return { ok: false, error: "اختر المورد" };
  if (!RETURN_SETTLEMENTS.includes(form.settlement)) return { ok: false, error: "اختر طريقة التسوية" };
  if (!form.lines?.length) return { ok: false, error: "أضف بندًا واحدًا على الأقل" };
  const lines = [];
  for (const [i, l] of form.lines.entries()) {
    const qty = parseQuantity(l.qty);
    if (!qty) return { ok: false, error: `البند ${i + 1}: الكمية لازم تكون رقمًا صحيحًا أكبر من صفر` };
    const line = { variant_id: l.variantId, quantity: String(qty) };
    if (!form.orderId) {
      const cost = parseCost(l.unitCost);
      if (!cost) return { ok: false, error: `البند ${i + 1}: اكتب سعر الشراء` };
      line.unit_cost = cost;
    }
    lines.push(line);
  }
  const note = String(form.note ?? "").trim();
  // A cash settlement is money coming BACK over the counter. It cannot be known at creation time
  // (the supplier decides), so the shift rides on the ACCEPT below; this only carries the wish.
  return {
    ok: true,
    payload: {
      supplier_id: form.supplierId,
      settlement: form.settlement,
      lines,
      ...(form.orderId ? { purchase_order_id: form.orderId } : {}),
      ...(note ? { note } : {}),
    },
  };
}

/**
 * The body of "the supplier agreed": a CASH settlement received over the counter puts the money
 * into the open drawer, so the shift goes with the acceptance. A credit or replacement settlement
 * moves no money and names no shift (the backend refuses one).
 */
export function buildReturnAcceptance(supplierReturn, { sessionId = null } = {}) {
  const cash = String(supplierReturn?.settlement ?? "") === "cash";
  if (cash && !sessionId) {
    return { ok: false, error: "تسوية نقدية تُعاد إلى الدرج: افتح وردية أولًا أو اقبل التسوية الآجلة" };
  }
  return { ok: true, payload: cash ? { session_id: sessionId } : {} };
}

/* ------------------------------------------------------------- mapping */

export function supplierFromApi(s) {
  const st = s.statement ?? null;
  return {
    id: s.id,
    name: s.name,
    company: s.company ?? "",
    agent: s.contact_name ?? "",
    phone: s.phone ?? "",
    city: s.city ?? "",
    address: s.address ?? "",
    notes: s.notes ?? "",
    status: s.status,
    // All derived by the backend from documents, never stored: nothing here can drift.
    total: st?.total_supplied ?? "0.00",
    ordersCount: st?.orders_count ?? 0,
    lastDeal: st?.last_order_date ?? null,
    items: st?.items_count ?? 0,
    paid: st?.paid ?? "0.00",
    credit: st?.credit_returns ?? "0.00",
    balance: st?.balance ?? "0.00",
  };
}

export function orderFromApi(o, { suppliers = {}, variants = {} } = {}) {
  const items = (o.lines ?? []).map((l) => ({
    lineId: l.id ?? null,
    variantId: l.variant_id,
    // The server names the line now; the sellable catalog is only a fallback for older
    // responses. A line no source can name is a deleted item, not a dash.
    name: l.product_name ?? variants[l.variant_id]?.productName ?? "صنف محذوف",
    color: l.color ?? variants[l.variant_id]?.color ?? "",
    size: l.size ?? variants[l.variant_id]?.size ?? "",
    qty: l.quantity,
    // Arrived so far; the gap is what a partial receipt may still bring.
    quantityReceived: l.quantity_received ?? 0,
    remaining: Math.max(0, l.quantity - (l.quantity_received ?? 0)),
    unitCost: l.unit_cost,
    total: l.line_total,
  }));
  return {
    id: o.id,
    number: o.number,
    date: o.order_date,
    supplierId: o.supplier_id ?? null,
    // No supplier named at receiving is a fact, not a deleted supplier.
    supplierName: o.supplier_id ? (suppliers[o.supplier_id] ?? "مورّد محذوف") : "بدون مورد",
    items,
    pieces: items.reduce((s, i) => s + i.qty, 0),
    total: o.total,
    paid: o.paid,
    balance: o.balance,
    receipt: o.status, // draft | received | cancelled
    payment: o.payment_status, // unpaid | partial | paid
    note: o.note ?? "",
    warehouseId: o.warehouse_id,
  };
}

export function returnFromApi(r, { suppliers = {}, variants = {}, orders = {} } = {}) {
  const items = (r.lines ?? []).map((l) => ({
    variantId: l.variant_id,
    name: l.product_name ?? variants[l.variant_id]?.productName ?? "صنف محذوف",
    color: l.color ?? variants[l.variant_id]?.color ?? "",
    size: l.size ?? variants[l.variant_id]?.size ?? "",
    qty: l.quantity,
    unitCost: l.unit_cost,
    total: l.line_total,
  }));
  return {
    id: r.id,
    number: r.number,
    date: r.return_date,
    supplierId: r.supplier_id,
    supplierName: suppliers[r.supplier_id] ?? "مورّد محذوف",
    orderId: r.purchase_order_id ?? null,
    poNumber: orders[r.purchase_order_id] ?? "فاتورة غير معروفة",
    settlement: r.settlement,
    status: r.status,
    amount: r.total,
    qty: items.reduce((s, i) => s + i.qty, 0),
    items,
    note: r.note ?? "",
  };
}

/* ------------------------------------------------------------- summaries */

/**
 * Orders summary. A cancelled/draft order owes nothing and is not
 * "supplied". A PARTIALLY received order already put stock on the shelf and
 * money on the payable, so it counts — at its received balance, which the
 * server derives from what arrived, not the full order total. Pieces count
 * what arrived. An order with no supplier owes nobody and is never
 * "unpaid".
 */
export function purchasesSummary(rows) {
  const live = rows.filter((r) => r.receipt === "received" || r.receipt === "partially_received");
  const arrivedPieces = (r) =>
    r.receipt === "partially_received"
      ? (r.items ?? []).reduce((s, i) => s + (i.quantityReceived ?? 0), 0)
      : r.pieces;
  return {
    count: rows.length,
    receivedCount: live.length,
    total: sumMoney(live.map((r) => r.total)),
    paid: sumMoney(live.map((r) => r.paid)),
    balance: sumMoney(live.map((r) => r.balance)),
    pieces: live.reduce((s, r) => s + arrivedPieces(r), 0),
    unpaidCount: live.filter((r) => r.supplierId && r.payment !== "paid").length,
  };
}

export function suppliersSummary(rows) {
  return {
    count: rows.length,
    active: rows.filter((r) => r.status === "active").length,
    total: sumMoney(rows.map((r) => r.total)),
    // What the shop owes. A supplier in credit (negative) is NOT netted against another's debt in this number.
    owed: sumMoney(rows.filter((r) => toMinor(r.balance) > 0).map((r) => r.balance)),
    inCredit: sumMoney(rows.filter((r) => toMinor(r.balance) < 0).map((r) => r.balance)),
  };
}

/** Returns summary: money only counts once the supplier accepted it. */
export function returnsSummary(rows) {
  const accepted = rows.filter((r) => r.status === "accepted");
  const by = (settlement) => sumMoney(accepted.filter((r) => r.settlement === settlement).map((r) => r.amount));
  return {
    count: rows.length,
    qty: rows.reduce((s, r) => s + r.qty, 0),
    review: rows.filter((r) => r.status === "review").length,
    pendingAmount: sumMoney(rows.filter((r) => r.status === "review").map((r) => r.amount)),
    credit: by("credit"),
    cash: by("cash"),
  };
}

export function filterOrders(rows, { term = "", supplierId = "", receipt = "", payment = "" } = {}) {
  const t = term.trim();
  return rows.filter((r) => {
    if (t && !(foldedIncludes(r.number, t) || foldedIncludes(r.supplierName, t))) return false;
    if (supplierId && r.supplierId !== supplierId) return false;
    if (receipt && r.receipt !== receipt) return false;
    if (payment && r.payment !== payment) return false;
    return true;
  });
}

/** The backend's refusal -> one clear Arabic sentence. Unknown errors keep their own text. */
export function purchasingErrorMessage(err) {
  const status = err?.status;
  const text = String(err?.detail ?? err?.message ?? "");
  if (/already received/i.test(text)) return "سُجّلت هذه الفاتورة كمستلمة سابقاً";
  if (/supplier return instead/i.test(text)) return "لا يمكن إلغاء الفاتورة المستلمة. سجّل مرتجعًا للمورد بدلًا منها";
  if (/more than what is still owed/i.test(text)) return "المبلغ أكبر من المتبقي على الفاتورة";
  if (/open a shift|OPEN shift/i.test(text)) return "الدفع النقدي يتطلب وردية مفتوحة";
  if (/still returnable/i.test(text)) return "الكمية المرتجعة أكبر من المتاح للإرجاع على هذه الفاتورة";
  if (/already (accepted|rejected)/i.test(text)) return "خُصم هذا المرتجع سابقاً";
  if (/already exists/i.test(text)) return "يوجد مورد بنفس الاسم";
  if (/inactive/i.test(text)) return "هذا المورد موقوف";
  if (/insufficient|cannot|below zero/i.test(text) && /stock/i.test(text)) return "المخزون الحالي أقل من الكمية المرتجعة";
  if (/Idempotency-Key reused/i.test(text)) return "أُرسل الطلب بالمفتاح نفسه ببيانات مختلفة. أعد المحاولة";
  if (status === 403) return "غير مسموح لك بهذه العملية. تلزم صلاحية مدير";
  if (status === 404) return "العنصر غير موجود";
  if (status === 0 || status >= 500) return "تعذّر الاتصال بالخادم. أعد المحاولة";
  return text || "حصل خطأ غير متوقع";
}
