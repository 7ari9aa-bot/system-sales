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

export const PAYMENT_METHODS = ["cash", "card", "wallet", "bank_transfer", "cheque"];
export const RETURN_SETTLEMENTS = ["credit", "cash", "replace"];

export const RECEIPT_LABEL = {
  draft: "مسودة",
  sent: "طلب من مورد",
  partially_received: "استلام جزئي",
  received: "مستلمة",
  closed_short: "مُغلقة على ناقص",
  cancelled: "ملغاة",
};
export const PAYMENT_LABEL = { unpaid: "غير مدفوعة", partial: "مدفوعة جزئيًا", paid: "مدفوعة بالكامل" };
export const RETURN_STATUS_LABEL = { review: "بانتظار المورد", accepted: "مقبول", partial: "قبول جزئي", rejected: "مرفوض", cancelled: "ملغي" };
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
export function addLine(lines, { variantId, label, qty, unitCost, ...meta }) {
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
  return { ok: true, lines: [...lines, { variantId, label, qty: q, unitCost: cost, total: lineTotal(q, cost), ...meta }] };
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
  if (form.supplierId && supplierName) return { ok: false, error: "سمِّ المورد مرة واحدة: اختره من القائمة أو اكتب اسمه، لا الاثنين" };
  if (supplierName.length > 255) return { ok: false, error: "اسم المورد أطول من 255 حرفًا" };
  if (!form.warehouseId) return { ok: false, error: "اختر المخزن الذي ستدخل فيه البضاعة" };
  if (!form.lines?.length) return { ok: false, error: "أضف بندًا واحدًا على الأقل قبل الحفظ" };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(form.date ?? ""))) return { ok: false, error: "اختر تاريخ الفاتورة" };
  const note = String(form.note ?? "").trim();
  if (note.length > 255) return { ok: false, error: "الملاحظة أطول من 255 حرفًا" };
  // Supplier document facts (SPEC 2026-12-23). Every one is OPTIONAL and is
  // sent only when the person actually filled it, so a plain receiving keeps
  // the exact old payload. Field names are the spec names the parallel
  // backend is built to: supplier_invoice_ref / supplier_invoice_date /
  // vat_rate / vat_amount / payment_terms_days / due_date / expected_at.
  const invoiceRef = String(form.supplierInvoiceRef ?? "").trim();
  if (invoiceRef.length > 64) return { ok: false, error: "رقم فاتورة المورد أطول من 64 حرفًا" };
  const invoiceDate = String(form.supplierInvoiceDate ?? "").trim();
  if (invoiceDate && !/^\d{4}-\d{2}-\d{2}$/.test(invoiceDate)) return { ok: false, error: "اختر تاريخ فاتورة المورد" };
  let vatRate;
  if (String(form.vatRate ?? "").trim() !== "") {
    const r = Number(String(form.vatRate).replace(",", "."));
    if (!Number.isFinite(r) || r < 0 || r > 100) return { ok: false, error: "نسبة الضريبة لازم تكون بين صفر و100" };
    vatRate = String(r);
  }
  let vatAmount;
  if (String(form.vatAmount ?? "").trim() !== "") {
    vatAmount = parseCost(form.vatAmount);
    if (!vatAmount) return { ok: false, error: "مبلغ الضريبة لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
  }
  let discountAmount;
  if (String(form.discountAmount ?? "").trim() !== "") {
    discountAmount = parseCost(form.discountAmount);
    if (!discountAmount) return { ok: false, error: "مبلغ الخصم لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
  }
  let freightAmount;
  if (String(form.freightAmount ?? "").trim() !== "") {
    freightAmount = parseCost(form.freightAmount);
    if (!freightAmount) return { ok: false, error: "مبلغ الشحن لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
  }
  let termsDays;
  if (String(form.paymentTermsDays ?? "").trim() !== "") {
    termsDays = parseQuantity(form.paymentTermsDays) ?? (String(form.paymentTermsDays).trim() === "0" ? 0 : null);
    if (termsDays === null || termsDays > 3650) return { ok: false, error: "أيام الأجل لازم تكون رقمًا صحيحًا" };
  }
  const typedDue = String(form.dueDate ?? "").trim();
  // A due date that is exactly order_date+terms is the form's preview, not
  // an explicit agreement: omit it so the server derives from the supplier
  // invoice date (its base), instead of pinning the wrong base here.
  const dueDate = typedDue && !(termsDays != null && typedDue === addDaysIso(form.date, termsDays)) ? typedDue : "";
  if (dueDate && !/^\d{4}-\d{2}-\d{2}$/.test(dueDate)) return { ok: false, error: "اختر تاريخ الاستحقاق" };
  const expectedAt = String(form.expectedAt ?? "").trim();
  if (expectedAt && !/^\d{4}-\d{2}-\d{2}$/.test(expectedAt)) return { ok: false, error: "اختر تاريخ التسليم المتوقع" };
  // Inline new models: lines whose variant does not exist yet carry
  // `newModel` + colour/size + selling price. They travel as `new_models`
  // grouped by model so the server creates model+variants+price and the
  // purchase in ONE transaction (zero-qty cells never become lines, so no
  // zero variants are created — HAMED's default). Existing-variant lines
  // keep the old shape untouched.
  const existing = form.lines.filter((l) => !l.newModel);
  const fresh = form.lines.filter((l) => l.newModel);
  const newModels = [];
  for (const l of fresh) {
    const name = String(l.newModel.name ?? "").trim();
    if (!name) return { ok: false, error: "اكتب اسم الموديل الجديد" };
    const selling = parseCost(l.sellingPrice ?? l.newModel.sellingPrice);
    if (!selling || toMinor(selling) <= 0) return { ok: false, error: `اكتب سعر بيع «${name}»` };
    // Backend contract (NewModelIn): title + variants[] each carrying
    // option_values and its OWN selling_price. The old {name, color, size}
    // shape 422s on every inline-model entry.
    let group = newModels.find((g) => g.title === name);
    if (!group) {
      group = { title: name, variants: [] };
      if (l.newModel.categoryId) group.category_id = l.newModel.categoryId;
      newModels.push(group);
    }
    const optionValues = {};
    if (String(l.color ?? "").trim()) optionValues.color = String(l.color).trim();
    if (String(l.size ?? "").trim()) optionValues.size = String(l.size).trim();
    group.variants.push({
      option_values: optionValues,
      quantity: String(l.qty),
      unit_cost: l.unitCost,
      selling_price: parseCost(l.variantSellingPrice) || selling,
    });
  }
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
      ...(invoiceRef ? { supplier_invoice_ref: invoiceRef } : {}),
      ...(invoiceDate ? { supplier_invoice_date: invoiceDate } : {}),
      ...(vatRate !== undefined ? { vat_rate: vatRate } : {}),
      ...(vatAmount ? { vat_amount: vatAmount } : {}),
      ...(form.vatIncluded ? { vat_included: true } : {}),
      ...(discountAmount ? { discount_amount: discountAmount } : {}),
      ...(freightAmount ? { freight_amount: freightAmount } : {}),
      ...(termsDays !== undefined ? { payment_terms_days: termsDays } : {}),
      ...(dueDate ? { due_date: dueDate } : {}),
      ...(expectedAt ? { expected_at: expectedAt } : {}),
      lines: existing.map((l) => ({ variant_id: l.variantId, quantity: String(l.qty), unit_cost: l.unitCost })),
      ...(newModels.length ? { new_models: newModels } : {}),
    },
  };
}

/** ISO date + whole days, in UTC so DST never shifts the due day. */
export function addDaysIso(iso, days) {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return "";
  d.setUTCDate(d.getUTCDate() + Number(days || 0));
  return d.toISOString().slice(0, 10);
}

/** Whole days from `fromIso` to `toIso` (negative = past). */
export function daysBetweenIso(fromIso, toIso) {
  const a = Date.parse(`${fromIso}T00:00:00Z`);
  const b = Date.parse(`${toIso}T00:00:00Z`);
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.round((b - a) / 86_400_000);
}

/**
 * Edit one already-added line in place (qty and/or unit cost). This is what
 * makes the duplicate-variant refusal («عدّل البند الموجود») actionable.
 */
export function editLine(lines, variantId, { qty, unitCost } = {}) {
  const at = lines.findIndex((l) => l.variantId === variantId);
  if (at < 0) return { ok: false, error: "البند غير موجود" };
  const q = qty === undefined ? lines[at].qty : parseQuantity(qty);
  if (!q) return { ok: false, error: "الكمية لازم تكون رقمًا صحيحًا أكبر من صفر" };
  const cost = unitCost === undefined ? lines[at].unitCost : parseCost(unitCost);
  if (!cost) return { ok: false, error: "سعر الشراء لازم يكون رقمًا بحد أقصى خانتين عشريتين" };
  const next = [...lines];
  next[at] = { ...lines[at], qty: q, unitCost: cost, total: lineTotal(q, cost) };
  return { ok: true, lines: next };
}

/**
 * VAT preview for the entry screen: rate% of the goods total, exact cents.
 * The server stays the truth; this only shows what will be recorded.
 */
export function vatPreview(goodsTotal, vatRate, { discountAmount = "0.00", vatIncluded = false } = {}) {
  const rate = Number(String(vatRate ?? "").replace(",", "."));
  if (!Number.isFinite(rate) || rate <= 0) return "0.00";
  const base = Math.max(0, toMinor(goodsTotal) - toMinor(parseCost(discountAmount) ?? "0.00"));
  // Included VAT is extracted from the gross (114 at 14% carries 14),
  // matching the server; added VAT is rate% of (goods - discount).
  const cents = Math.round(vatIncluded ? (base * rate) / (100 + rate) : (base * rate) / 100);
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
}

/**
 * Draft-edit payload: clearing a field must SAY so. The create builder
 * omits empty optionals, which on PATCH means "keep the old value" — a
 * cleared invoice ref / VAT / due date / supplier silently came back.
 * Here every clearable field is explicit (null when cleared), and VAT
 * follows the server freeze: unchanged rate+amount are omitted (the
 * charged amount stays frozen across line edits), a changed rate sends
 * vat_amount:null so the server re-derives, a changed amount is sent as
 * typed, and clearing both sends both nulls.
 */
export function buildPurchaseOrderEdit(form, initial) {
  const built = buildPurchaseOrder({ ...form, receiveNow: false });
  if (!built.ok) return built;
  const payload = { ...built.payload };
  delete payload.receive_now;
  const blank = (v) => String(v ?? "").trim() === "";
  // Supplier: exactly one of id / quick name / explicit none.
  if (form.supplierId) {
    payload.supplier_id = form.supplierId;
    payload.supplier_name = null;
  } else if (!blank(form.supplierName)) {
    payload.supplier_id = null;
    payload.supplier_name = String(form.supplierName).trim();
  } else {
    payload.supplier_id = null;
    payload.supplier_name = null;
  }
  payload.note = blank(form.note) ? null : String(form.note).trim();
  payload.supplier_invoice_ref = blank(form.supplierInvoiceRef) ? null : String(form.supplierInvoiceRef).trim();
  payload.supplier_invoice_date = blank(form.supplierInvoiceDate) ? null : form.supplierInvoiceDate;
  payload.discount_amount = blank(form.discountAmount) ? null : parseCost(form.discountAmount);
  payload.freight_amount = blank(form.freightAmount) ? null : parseCost(form.freightAmount);
  payload.payment_terms_days = blank(form.paymentTermsDays)
    ? null
    : (parseQuantity(form.paymentTermsDays) ?? (String(form.paymentTermsDays).trim() === "0" ? 0 : null));
  payload.expected_at = blank(form.expectedAt) ? null : form.expectedAt;
  // Due date: an explicit date wins; the terms preview (order+terms) is
  // omitted so the server derives from the invoice date; cleared is null.
  const typedDue = String(form.dueDate ?? "").trim();
  const terms = payload.payment_terms_days;
  if (!typedDue) payload.due_date = null;
  else if (terms != null && typedDue === addDaysIso(form.date, terms)) delete payload.due_date;
  else payload.due_date = typedDue;
  // VAT freeze / re-derive / clear, diffed against the draft as loaded.
  const normRate = (v) => (blank(v) ? null : String(Number(String(v).replace(",", "."))));
  const normAmount = (v) => (blank(v) ? null : parseCost(v));
  const rateNow = normRate(form.vatRate);
  const amountNow = normAmount(form.vatAmount);
  const rateWas = normRate(initial?.vatRate);
  const amountWas = normAmount(initial?.vatAmount);
  const includedNow = Boolean(form.vatIncluded);
  const includedWas = Boolean(initial?.vatIncluded);
  if (rateNow === rateWas && amountNow === amountWas && includedNow === includedWas) {
    delete payload.vat_rate;
    delete payload.vat_amount;
    delete payload.vat_included;
  } else if (rateNow === null && amountNow === null) {
    payload.vat_rate = null;
    payload.vat_amount = null;
    payload.vat_included = includedNow;
  } else if (amountNow !== amountWas && amountNow !== null) {
    payload.vat_rate = rateNow;
    payload.vat_amount = amountNow;
    payload.vat_included = includedNow;
  } else {
    // Rate (or included flag) changed, amount not restated: re-derive.
    payload.vat_rate = rateNow;
    payload.vat_amount = null;
    payload.vat_included = includedNow;
  }
  return { ok: true, payload };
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
  if (!lines.length) return { ok: false, error: "اكتب الكمية التي وصلت فعلًا (سليم أو تالف) في بند واحد على الأقل" };
  return { ok: true, payload: { lines } };
}

/** Validate a payment to a supplier. `owed` is the remaining balance
 * (order net balance, or the supplier balance on account) or null. */
export function buildPayment(form, { owed = null, sessionId = null, todayIso = null } = {}) {
  if (!form.supplierId) return { ok: false, error: "اختر المورد" };
  if (form.supplierStatus && form.supplierStatus !== "active") {
    return { ok: false, error: "هذا المورد موقوف — لا يمكن تسجيل دفعة له" };
  }
  const amount = parsePayment(form.amount);
  if (!amount) return { ok: false, error: "المبلغ لازم يكون رقمًا أكبر من صفر وبحد أقصى خانتين عشريتين" };
  if (!PAYMENT_METHODS.includes(form.method)) return { ok: false, error: "اختر طريقة الدفع" };
  if (owed !== null && toMinor(amount) > toMinor(owed)) {
    return { ok: false, error: `المبلغ أكبر من المتبقي المستحق (${owed})` };
  }
  const note = String(form.note ?? "").trim();
  if (note.length > 255) return { ok: false, error: "الملاحظة أطول من 255 حرفًا" };
  const reference = String(form.reference ?? "").trim();
  if (reference.length > 64) return { ok: false, error: "مرجع الدفعة أطول من 64 حرفًا" };
  const paidOn = String(form.paidOn ?? "").trim();
  if (paidOn && !/^\d{4}-\d{2}-\d{2}$/.test(paidOn)) return { ok: false, error: "اختر تاريخ الدفع" };
  if (paidOn && todayIso && paidOn > todayIso) return { ok: false, error: "تاريخ الدفع لا يمكن أن يكون في المستقبل" };
  // A postdated cheque is a payment method with its own due date; the date
  // is required so the cheque can be chased, never guessed, and it cannot
  // fall due before the day the cheque was handed over.
  const chequeDue = String(form.chequeDueDate ?? form.dueDate ?? "").trim();
  if (form.method === "cheque" && !/^\d{4}-\d{2}-\d{2}$/.test(chequeDue)) {
    return { ok: false, error: "اختر تاريخ استحقاق الشيك" };
  }
  if (form.method === "cheque" && chequeDue < (paidOn || todayIso || "")) {
    return { ok: false, error: "تاريخ استحقاق الشيك قبل تاريخ الدفع" };
  }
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
      ...(form.method === "cheque" ? { cheque_due_date: chequeDue } : {}),
      ...(paidOn ? { paid_on: paidOn } : {}),
      ...(reference ? { reference } : {}),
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
  const seen = new Set();
  for (const [i, l] of form.lines.entries()) {
    if (!l.variantId) return { ok: false, error: `البند ${i + 1}: اختر الصنف` };
    if (seen.has(l.variantId)) return { ok: false, error: `البند ${i + 1}: الصنف مكرر — اجمع الكميات في بند واحد` };
    seen.add(l.variantId);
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
export function buildReturnAcceptance(supplierReturn, { sessionId = null, acceptedLines = null } = {}) {
  const cash = String(supplierReturn?.settlement ?? "") === "cash";
  const lines = acceptedLines
    ? acceptedLines.map((l) => ({ variant_id: l.variantId, accepted_quantity: l.acceptedQty }))
    : null;
  const anyAccepted = !lines || lines.some((l) => l.accepted_quantity > 0);
  if (cash && anyAccepted && !sessionId) {
    return { ok: false, error: "تسوية نقدية تُعاد إلى الدرج: افتح وردية أولًا أو اقبل التسوية الآجلة" };
  }
  return {
    ok: true,
    payload: {
      ...(cash && anyAccepted ? { session_id: sessionId } : {}),
      ...(lines ? { lines } : {}),
    },
  };
}

/** The return note that travels with the goods — print and WhatsApp share one text. */
export function returnDocumentText(ret, { shopName = "" } = {}) {
  const lines = (ret.items ?? []).map(
    (i) => `- ${[i.name, i.color, i.size].filter(Boolean).join(" / ")} ×${i.qty}`,
  );
  return [
    `إذن إرجاع بضاعة ${ret.number}${shopName ? ` — ${shopName}` : ""}`,
    `المورد: ${ret.supplierName}`,
    ret.orderId ? `فاتورة التوريد: ${ret.poNumber}` : "بدون ربط بفاتورة توريد",
    `التاريخ: ${ret.date}`,
    ...lines,
    `إجمالي القطع: ${ret.qty} — القيمة: ${ret.amount}`,
    `التسوية عند القبول: ${SETTLEMENT_LABEL[ret.settlement] ?? ret.settlement}`,
    ret.note ? `ملاحظة: ${ret.note}` : "",
    "توقيع استلام المورد: ____________",
  ]
    .filter(Boolean)
    .join("\n");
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
    email: s.email ?? "",
    taxId: s.tax_registration_number ?? s.tax_id ?? "",
    paymentTermsDays: s.payment_terms_days ?? null,
    aging: s.aging ?? st?.aging ?? null,
    // All derived by the backend from documents, never stored: nothing here can drift.
    total: st?.total_supplied ?? "0.00",
    ordersCount: st?.orders_count ?? 0,
    lastDeal: st?.last_order_date ?? null,
    items: st?.items_count ?? 0,
    paid: st?.paid ?? "0.00",
    credit: st?.credit_returns ?? "0.00",
    cashReturns: st?.cash_returns ?? "0.00",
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
    quantityReceivedGood: l.quantity_received_good ?? l.quantity_received ?? 0,
    remaining: Math.max(0, l.quantity - (l.quantity_received ?? 0) - (l.quantity_closed_short ?? 0)),
    quantityClosedShort: l.quantity_closed_short ?? 0,
    productId: l.product_id ?? variants[l.variant_id]?.productId ?? null,
    sku: l.sku ?? variants[l.variant_id]?.sku ?? "",
    barcode: l.barcode ?? variants[l.variant_id]?.barcode ?? "",
    sellingPrice: l.selling_price ?? (variants[l.variant_id]?.sellPrice != null ? String(variants[l.variant_id].sellPrice) : null),
    unitCost: l.unit_cost,
    total: l.line_total,
  }));
  return {
    id: o.id,
    number: o.number,
    date: o.order_date,
    supplierId: o.supplier_id ?? null,
    // No supplier named at receiving is a fact, not a deleted supplier.
    supplierName: o.supplier_id ? (o.supplier_name ?? suppliers[o.supplier_id] ?? "مورّد محذوف") : "بدون مورد",
    supplierStatus: o.supplier_status ?? null,
    items,
    pieces: items.reduce((s, i) => s + i.qty, 0),
    total: o.total,
    paid: o.paid,
    balance: o.balance,
    receipt: o.status, // draft | received | cancelled
    payment: o.payment_status, // unpaid | partial | paid
    note: o.note ?? "",
    warehouseId: o.warehouse_id,
    warehouseName: o.warehouse_name ?? "",
    supplierInvoiceRef: o.supplier_invoice_ref ?? o.invoice_ref ?? "",
    supplierInvoiceDate: o.supplier_invoice_date ?? o.invoice_date ?? null,
    vatRate: o.vat_rate ?? null,
    vatAmount: o.vat_amount ?? null,
    vatIncluded: Boolean(o.vat_included),
    discountAmount: o.discount_amount ?? "0.00",
    freightAmount: o.freight_amount ?? "0.00",
    grandTotal: o.grand_total ?? o.total,
    paymentTermsDays: o.payment_terms_days ?? null,
    dueDate: o.due_date ?? null,
    expectedAt: o.expected_at ?? null,
    sentAt: o.sent_at ?? null,
    sentChannel: o.sent_channel ?? null,
    sentCount: o.sent_count ?? 0,
    closedShortAt: o.closed_short_at ?? null,
    closeReason: o.close_short_reason ?? "",
  };
}

export function returnFromApi(r, { suppliers = {}, variants = {}, orders = {} } = {}) {
  const items = (r.lines ?? []).map((l) => ({
    variantId: l.variant_id,
    name: l.product_name ?? variants[l.variant_id]?.productName ?? "صنف محذوف",
    color: l.color ?? variants[l.variant_id]?.color ?? "",
    size: l.size ?? variants[l.variant_id]?.size ?? "",
    qty: l.quantity,
    acceptedQty: l.accepted_quantity ?? null,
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
    acceptedQty: items.reduce((s, i) => s + (i.acceptedQty ?? 0), 0),
    items,
    note: r.note ?? "",
    decidedAt: r.decided_at ?? null,
    createdAt: r.created_at ?? null,
    replacementOrderId: r.replacement_purchase_order_id ?? null,
    replacementNumber: orders[r.replacement_purchase_order_id] ?? null,
  };
}

/* ------------------------------------------------------------- summaries */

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

/**
 * Returns summary: money only counts once the supplier accepted it (partial
 * acceptances at their accepted total). Cash is reported where it went —
 * the drawer — and never netted against what the shop still owes.
 * `todayIso` is the shop-clock (Cairo) date, for pending age.
 */
export function returnsSummary(rows, { todayIso = "" } = {}) {
  const accepted = rows.filter((r) => r.status === "accepted" || r.status === "partial");
  const by = (settlement) => sumMoney(accepted.filter((r) => r.settlement === settlement).map((r) => r.amount));
  const pending = rows.filter((r) => r.status === "review");
  const ages = pending
    .map((r) => (todayIso && r.date ? Math.round((Date.parse(todayIso) - Date.parse(r.date)) / 86400000) : null))
    .filter((d) => d !== null && d >= 0);
  return {
    count: rows.length,
    qty: rows.reduce((s, r) => s + r.qty, 0),
    review: pending.length,
    pendingAmount: sumMoney(pending.map((r) => r.amount)),
    oldestPendingDays: ages.length ? Math.max(...ages) : null,
    credit: by("credit"),
    cash: by("cash"),
    replaceAwaiting: accepted.filter((r) => r.settlement === "replace" && !r.replacementOrderId).length,
  };
}

/** Client filter over the fully-paged list; dates are shop-clock, inclusive. */
export function filterReturns(rows, { term = "", supplierId = "", settlement = "", status = "", dateFrom = "", dateTo = "" } = {}) {
  const t = term.trim();
  return rows.filter((r) => {
    if (t && !(foldedIncludes(r.number, t) || foldedIncludes(r.supplierName, t) || r.items.some((i) => foldedIncludes(i.name, t)))) return false;
    if (supplierId && r.supplierId !== supplierId) return false;
    if (settlement && r.settlement !== settlement) return false;
    if (status && r.status !== status) return false;
    if (dateFrom && r.date < dateFrom) return false;
    if (dateTo && r.date > dateTo) return false;
    return true;
  });
}

export function filterOrders(rows, { term = "", supplierId = "", receipt = "", payment = "" } = {}) {
  const t = term.trim();
  return rows.filter((r) => {
    if (t && !(foldedIncludes(r.number, t) || foldedIncludes(r.supplierName, t) || foldedIncludes(r.supplierInvoiceRef ?? "", t))) return false;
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
  if (/credit return.*more than what is still owed/i.test(text)) return "قيمة المرتجع الآجل أكبر من المستحق الحالي — سوِّ الباقي نقدًا";
  if (/more than what is still owed/i.test(text)) return "المبلغ أكبر من المتبقي المستحق";
  if (/more than the supplier balance/i.test(text)) return "المبلغ أكبر من رصيد المورد المستحق";
  if (/cheque_due_date cannot be before/i.test(text)) return "تاريخ استحقاق الشيك قبل تاريخ الدفع";
  if (/paid_on cannot be in the future/i.test(text)) return "تاريخ الدفع لا يمكن أن يكون في المستقبل";
  if (/did not come out of a cash drawer/i.test(text)) return "هذه الدفعة لم تخرج من درج، فلا تعود إليه";
  if (/cannot be sent/i.test(text)) return "لا يُرسل هذا الطلب للمورد في حالته الحالية";
  if (/good units received/i.test(text)) return "الكمية المرتجعة أكبر من السليم المستلم على هذه الفاتورة";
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

/* ------------------------------------------- aging, alerts, handoff */

/** An order still owes money: arrived (incl. partial/closed-short), has a supplier, balance > 0. */
export const orderOwes = (r) =>
  Boolean(r?.supplierId) &&
  ["received", "partially_received", "closed_short"].includes(r.receipt) &&
  toMinor(r.balance ?? "0") > 0;

/** Plain-text order document for preview / WhatsApp / print. No auto-send anywhere. */
export function purchaseDocumentText(order, { supplierPhone = "" } = {}) {
  if (!order) return "";
  const lines = (order.items ?? []).map(
    (it, i) => `${i + 1}. ${[it.name, it.color, it.size].filter(Boolean).join(" · ")} × ${it.qty} — ${it.unitCost} = ${it.total}`,
  );
  return [
    `طلب توريد ${order.number}`,
    `المورد: ${order.supplierName}${supplierPhone ? ` (${supplierPhone})` : ""}`,
    `التاريخ: ${order.date}`,
    ...(order.expectedAt ? [`التسليم المتوقع: ${order.expectedAt}`] : []),
    ...lines,
    `قيمة البضاعة: ${order.total}`,
    ...(order.discountAmount && toMinor(order.discountAmount) > 0 ? [`خصم: -${order.discountAmount}`] : []),
    ...(order.vatAmount && toMinor(order.vatAmount) > 0
      ? [`ضريبة${order.vatRate ? ` ${order.vatRate}%` : ""}${order.vatIncluded ? " (داخل الأسعار)" : ""}: ${order.vatAmount}`]
      : []),
    ...(order.freightAmount && toMinor(order.freightAmount) > 0 ? [`شحن: ${order.freightAmount}`] : []),
    `الإجمالي: ${order.grandTotal ?? order.total}`,
    ...(order.dueDate ? [`الاستحقاق: ${order.dueDate}`] : []),
    ...(order.note ? [`ملاحظة: ${order.note}`] : []),
  ].join("\n");
}


/* --------------------------------- backend summary / aging / barcode */

/** GET /purchase-orders/summary -> the header strip, reconciled server-side. */
export function summaryFromApi(raw) {
  if (!raw) return null;
  return {
    countsByStatus: raw.counts_by_status ?? {},
    invoicesTotal: raw.invoices_total ?? 0,
    openPayable: raw.open_payable ?? "0.00",
    overdue: raw.overdue ?? "0.00",
    dueNext7Days: raw.due_next_7_days ?? "0.00",
    unallocated: raw.unallocated ?? "0.00",
    totalReceived: raw.total_received ?? "0.00",
    paid: raw.paid ?? "0.00",
    creditReturns: raw.credit_returns ?? "0.00",
    balance: raw.balance ?? "0.00",
    supplierCredit: raw.supplier_credit ?? "0.00",
    unpaidCount: raw.unpaid_count ?? 0,
    piecesReceived: raw.pieces_received ?? 0,
    partialPendingOrders: raw.partial_pending_orders ?? 0,
    partialPendingQuantity: raw.partial_pending_quantity ?? 0,
    partialPendingValue: raw.partial_pending_value ?? "0.00",
  };
}

const AGING_BUCKETS = [
  ["current", "current"],
  ["days_1_30", "d1_30"],
  ["days_31_60", "d31_60"],
  ["days_61_90", "d61_90"],
  ["days_90_plus", "d90plus"],
  ["no_due_date", "noDueDate"],
];

/**
 * GET /supplier-payments/aging -> buckets with NET amounts (unallocated
 * money and excess credit already FIFO-settled server-side). Counts are
 * documents per bucket. This replaces re-aging a page of orders locally,
 * which double-counted every unallocated payment.
 */
export function agingFromApi(raw) {
  const buckets = Object.fromEntries(
    AGING_BUCKETS.map(([, key]) => [key, { count: 0, amount: "0.00", rows: [] }]),
  );
  if (!raw) return { ...buckets, total: "0.00", unallocated: "0.00", dueNext7Days: "0.00", documents: [] };
  const documents = [];
  for (const entry of raw.suppliers ?? []) {
    for (const doc of entry.documents ?? []) {
      documents.push({
        purchaseOrderId: doc.purchase_order_id,
        number: doc.number,
        supplierId: doc.supplier_id,
        supplierName: doc.supplier_name,
        status: doc.status,
        orderDate: doc.order_date,
        dueDate: doc.due_date,
        supplierInvoiceRef: doc.supplier_invoice_ref,
        balance: doc.balance,
        bucket: doc.bucket,
        daysOverdue: doc.days_overdue,
      });
    }
  }
  for (const [apiKey, key] of AGING_BUCKETS) {
    const docs = documents.filter((d) => d.bucket === apiKey);
    buckets[key] = {
      count: docs.length,
      amount: raw.totals?.[apiKey] ?? sumMoney(docs.map((d) => d.balance)),
      rows: docs,
    };
  }
  return {
    ...buckets,
    total: raw.totals?.total ?? "0.00",
    unallocated: raw.totals?.unallocated ?? "0.00",
    dueNext7Days: raw.totals?.due_next_7_days ?? "0.00",
    documents,
  };
}

/**
 * GET /purchase-orders/{id}/barcode-labels -> label rows. Copies are the
 * GOOD quantity the server counted; a row without a barcode needs the
 * assign-missing call, never a SKU printed as if it were a barcode.
 */
export function barcodeLabelsFromApi(rows) {
  return (rows ?? []).map((r) => ({
    variantId: r.variant_id,
    productId: r.product_id ?? null,
    productName: r.product_name ?? "صنف محذوف",
    color: r.color ?? "",
    size: r.size ?? "",
    sku: r.sku ?? "",
    barcode: r.barcode ?? "",
    needsBarcode: Boolean(r.needs_barcode ?? !r.barcode),
    sellPrice: r.selling_price ?? null,
    qty: r.copies ?? 0,
  })).filter((row) => row.qty > 0);
}

/**
 * Serial / dozen-pack entry, validated as typed: pack count and every
 * size count must be whole numbers ("2.5" and "2abc" are refused, never
 * truncated by parseInt), a size with a count but no variant in a chosen
 * colour is named instead of silently dropped, and quantities stay
 * inside the backend's per-line cap.
 * Input: { variantsByColorSize, colors, sizes, curveCounts, packCount, unitCost }
 * where variantsByColorSize maps `${color}__${size}` -> variant.
 */
export function parseSerialLines({ variantsByColorSize = {}, colors = [], sizes = [], curveCounts = {}, packCount, unitCost } = {}) {
  const packs = parseQuantity(packCount);
  if (!packs) return { ok: false, error: "عدد السيريات لازم يكون رقمًا صحيحًا أكبر من صفر" };
  const cost = parseCost(unitCost);
  if (!cost) return { ok: false, error: "اكتب سعر شراء القطعة (رقم بحد أقصى خانتين عشريتين، والصفر مسموح)" };
  if (!colors.length) return { ok: false, error: "اختر اللون المطلوب" };
  const counts = {};
  let perPack = 0;
  for (const size of sizes) {
    const raw = String(curveCounts[size] ?? "").trim();
    if (!raw || /^0+(\.0+)?$/.test(raw)) { counts[size] = 0; continue; }
    const n = parseQuantity(raw);
    if (!n) return { ok: false, error: `توزيعة مقاس ${size} لازم تكون رقمًا صحيحًا (أو صفر)` };
    counts[size] = n;
    perPack += n;
  }
  if (perPack <= 0) return { ok: false, error: "اكتب توزيعة السيريا: قطعة واحدة على الأقل في مقاس واحد" };
  const lines = [];
  for (const color of colors) {
    for (const size of sizes) {
      const qty = counts[size] * packs;
      if (!qty) continue;
      if (qty > 1_000_000) return { ok: false, error: `كمية ${color} مقاس ${size} كبيرة جدًا` };
      const variant = variantsByColorSize[`${color}__${size}`];
      if (!variant) {
        return { ok: false, error: `لا توجد تركيبة ${color} مقاس ${size} في هذا الموديل — صفّر توزيعتها أو أنشئها أولًا` };
      }
      lines.push({
        variantId: variant.id,
        label: [variant.productName, variant.color, variant.size].filter(Boolean).join(" · "),
        qty,
        unitCost: cost,
      });
    }
  }
  if (!lines.length) return { ok: false, error: "لا توجد بنود بعد." };
  return { ok: true, lines, packs, perPack, totalPieces: perPack * packs * colors.length };
}
