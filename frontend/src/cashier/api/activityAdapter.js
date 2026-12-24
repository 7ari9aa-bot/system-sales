/**
 * Operations log: backend timeline event -> the row the table renders. Pure, so it is unit-tested.
 *
 * The backend sends structured fields (subject / before / after / reason) plus a machine
 * token in `detail` (a movement reason, a lifecycle state); this file turns the tokens
 * into readable text. Arabic is the fallback copy; the page re-localizes kind labels
 * through i18n and passes `lang` here for the detail sentence.
 */
import { fromMinor, toMinor } from "./money";

export const ACTIVITY_PAGE = 200;

export const ACTIVITY_KINDS = [
  "sale", "void", "return", "exchange", "discount", "price_change", "cash_movement",
  "customer_account", "purchase", "supplier_return", "supplier_payment", "expense",
  "inventory", "stock_adjustment", "shift", "settings_change", "permission_change", "login", "catalog",
];

/** Filter chips: one tap answers one review question (composite reference: Shopify
 *  event groups + Lightspeed adjustment reasons). */
export const ACTIVITY_GROUPS = [
  { key: "sales", kinds: ["sale", "return", "exchange"], ar: "بيع ومرتجعات", en: "Sales & returns" },
  { key: "exceptions", kinds: ["void", "discount", "price_change"], ar: "خصومات وإلغاءات", en: "Discounts & voids" },
  { key: "drawer", kinds: ["cash_movement", "shift"], ar: "درج وورديات", en: "Drawer & shifts" },
  { key: "stock", kinds: ["inventory", "stock_adjustment", "catalog"], ar: "مخزون ومنتجات", en: "Stock & products" },
  { key: "suppliers", kinds: ["purchase", "supplier_return", "supplier_payment", "expense"], ar: "موردون ومصروفات", en: "Suppliers & expenses" },
  { key: "accounts", kinds: ["customer_account"], ar: "حسابات عملاء", en: "Customer accounts" },
  { key: "settings", kinds: ["settings_change", "permission_change", "login"], ar: "إعدادات وصلاحيات", en: "Settings & access" },
];

const MOVEMENT_REASONS = {
  sale: ["بيع", "Sale"],
  return: ["مرتجع عميل", "Customer return"],
  return_reversal: ["عكس مرتجع", "Return reversal"],
  purchase: ["توريد", "Purchase receipt"],
  adjustment: ["تسوية جرد", "Stock adjustment"],
  damage: ["تالف", "Damage"],
  supplier_return: ["مرتجع لمورد", "Supplier return"],
  supplier_return_reversal: ["رجوع مرتجع مورد للرف", "Supplier return back on shelf"],
  transfer: ["تحويل", "Transfer"],
  transfer_in: ["تحويل وارد", "Transfer in"],
  transfer_out: ["تحويل صادر", "Transfer out"],
  opening_stock: ["رصيد افتتاحي", "Opening stock"],
};
const DIRECTIONS = { in: ["دخول", "in"], out: ["خروج", "out"], adjust: ["تسوية", "adjust"] };
const RETURN_STATUS = {
  pending: ["قيد المراجعة", "Pending review"],
  review: ["بانتظار المورد", "Awaiting supplier"],
  accepted: ["مقبول", "Accepted"],
  partial: ["قبول جزئي", "Partially accepted"],
  rejected: ["مرفوض", "Rejected"],
  cancelled: ["ملغي", "Cancelled"],
};
const TOKENS = {
  opened: ["تم فتح الوردية", "Shift opened"],
  closed: ["تم إغلاق الوردية", "Shift closed"],
  created: ["تم إنشاء أمر الشراء", "Purchase created"],
  received: ["تم استلام البضاعة", "Goods received"],
  cancelled: ["تم إلغاء أمر الشراء", "Purchase cancelled"],
  payment: ["دفعة مورد", "Supplier payment"],
  payment_reversal: ["عكس دفعة مورد", "Supplier payment reversal"],
  charge: ["بيع آجل على الحساب", "Charge on account"],
  deposit: ["عربون / دفعة مقدمة", "Deposit"],
  deposit_applied: ["استخدام عربون", "Deposit applied"],
  adjustment: ["تسوية حساب", "Account adjustment"],
  reversal: ["عكس قيد حساب", "Account reversal"],
  pay_in: ["إيداع في الدرج", "Drawer pay-in"],
  pay_out: ["صرف من الدرج", "Drawer pay-out"],
  cash_drop: ["سحب نقدية من الدرج", "Cash drop"],
  float_adjust: ["تسوية عهدة الدرج", "Float adjustment"],
  login: ["تسجيل دخول", "Login"],
  logout: ["تسجيل خروج", "Logout"],
  void: ["إلغاء فاتورة", "Voided invoice"],
  discount: ["خصم على فاتورة", "Invoice discount"],
  price_change: ["تغيير سعر", "Price change"],
  "catalog.product_created": ["إضافة منتج", "Product added"],
  "catalog.product_updated": ["تعديل منتج", "Product edited"],
  "catalog.product_duplicated": ["نسخ منتج", "Product duplicated"],
  "catalog.products_bulk": ["تعديل جماعي للمنتجات", "Bulk product edit"],
  "catalog.products_exported": ["تصدير منتجات", "Products exported"],
  "catalog.taxonomy_renamed": ["إعادة تسمية تصنيف/علامة/موسم", "Category/brand/season renamed"],
  "catalog.taxonomy_merged": ["دمج تصنيف/علامة/موسم", "Category/brand/season merged"],
  "catalog.taxonomy_deleted": ["حذف تصنيف/علامة/موسم", "Category/brand/season deleted"],
  exchange: ["استبدال", "Exchange"],
  return: ["مرتجع عميل", "Customer return"],
  set: ["تغيير إعداد", "Setting changed"],
  reset: ["إعادة إعداد للافتراضي", "Setting reset"],
  bulk_set: ["تغيير إعدادات", "Settings changed"],
  restore: ["استرجاع إعدادات", "Settings restored"],
  "team.role_changed": ["تغيير دور عضو", "Member role changed"],
  "team.member_removed": ["إزالة عضو", "Member removed"],
  "team.member_invited": ["دعوة عضو", "Member invited"],
  posted: ["مصروف مسجل", "Expense posted"],
  voided: ["مصروف ملغي", "Expense voided"],
};

const pick = (pair, lang) => (pair ? pair[lang === "en" ? 1 : 0] : "");

/** "supplier_return / out" -> "مرتجع لمورد • خروج". Unknown stays visible, never blank. */
export function movementDetail(raw, lang = "ar") {
  const [reason = "", direction = ""] = String(raw ?? "").split(" / ");
  const why = pick(MOVEMENT_REASONS[reason], lang) || reason;
  const dir = pick(DIRECTIONS[direction], lang) || direction;
  return [why, dir].filter(Boolean).join(" • ");
}

/** Legacy "closed variance=-3.00" and the new structured shift row both read plainly. */
export function shiftDetail(raw, lang = "ar") {
  const text = String(raw ?? "");
  if (text === "opened") return pick(TOKENS.opened, lang);
  if (text === "closed") return pick(TOKENS.closed, lang);
  const m = text.match(/^closed variance=(-?\d+(?:\.\d+)?)$/);
  if (!m) return text;
  const minor = toMinor(m[1]);
  if (minor === 0) return lang === "en" ? "Shift closed with no variance" : "تم إغلاق الوردية بدون عجز أو زيادة";
  return minor < 0
    ? (lang === "en" ? `Shift closed • short ${fromMinor(-minor)}` : `تم إغلاق الوردية • عجز ${fromMinor(-minor)}`)
    : (lang === "en" ? `Shift closed • over ${fromMinor(minor)}` : `تم إغلاق الوردية • زيادة ${fromMinor(minor)}`);
}

/** Legacy void detail; the structured row carries original doc in before_value. */
export function voidDetail(raw, lang = "ar") {
  const parts = String(raw ?? "").split(" · ");
  const [, original = "", ...reason] = parts;
  return [
    pick(TOKENS.void, lang),
    original ? (lang === "en" ? `original ${original}` : `أصلها ${original}`) : "",
    reason.join(" · ").trim(),
  ].filter(Boolean).join(" • ");
}

export function supplierReturnDetail(raw, lang = "ar") {
  const text = String(raw ?? "");
  if (RETURN_STATUS[text]) return pick(RETURN_STATUS[text], lang);
  const at = text.lastIndexOf(" · ");
  if (at < 0) return text;
  const status = text.slice(at + 3);
  return `${text.slice(0, at)} • ${pick(RETURN_STATUS[status], lang) || status}`;
}

/** The one-line detail sentence for a structured row. */
export function detailText(row, lang = "ar") {
  const token = row.detailToken ?? "";
  if (row.type === "inventory" || row.type === "stock_adjustment") {
    return [row.subject, movementDetail(token, lang)].filter(Boolean).join(" • ");
  }
  if (row.type === "shift") {
    if (token === "closed" && row.before != null && row.after != null) {
      const variance = toMinor(row.after) - toMinor(row.before);
      if (variance !== 0) {
        return shiftDetail(`closed variance=${fromMinor(variance)}`, lang);
      }
    }
    return shiftDetail(token, lang);
  }
  if (row.type === "void") {
    return [
      pick(TOKENS.void, lang),
      row.before ? (lang === "en" ? `original ${row.before}` : `أصلها ${row.before}`) : "",
      row.reason ?? "",
    ].filter(Boolean).join(" • ");
  }
  if (row.type === "supplier_return") {
    return [row.subject, supplierReturnDetail(token, lang)].filter(Boolean).join(" • ");
  }
  if (row.type === "cash_movement") {
    const [reason = "", direction = ""] = token.split(" / ");
    return [pick(TOKENS[reason], lang) || reason, pick(DIRECTIONS[direction], lang), row.reason ?? ""]
      .filter(Boolean).join(" • ");
  }
  if (row.type === "discount") {
    return [
      pick(TOKENS.discount, lang),
      row.valuePct != null ? `${row.valuePct}%` : "",
      row.subject ?? "",
    ].filter(Boolean).join(" • ");
  }
  if (row.type === "price_change") {
    return [row.subject, row.before != null && row.after != null ? `${row.before} ← ${row.after}` : ""]
      .filter(Boolean).join(" • ");
  }
  const label = pick(TOKENS[token], lang);
  return [label || token, row.subject ?? "", row.reason ?? ""].filter(Boolean).join(" • ");
}

export function activityFromApi(e) {
  const quantity = e.quantity ?? (e.kind === "inventory" || e.kind === "stock_adjustment"
    ? (e.amount == null ? null : Number(e.amount))
    : null);
  const row = {
    id: e.event_key ?? `${e.kind}:${e.ref_id}:${e.doc}:${e.detail ?? ""}`,
    type: e.kind,
    date: e.occurred_at,
    doc: e.doc,
    detailToken: e.detail ?? "",
    // Money stays the backend's exact text; quantity rows carry no money.
    amount: quantity != null && (e.kind === "inventory" || e.kind === "stock_adjustment")
      ? null
      : (e.amount ?? null),
    quantity,
    employee: e.actor_name ?? "",
    employeeId: e.actor_id ?? null,
    approver: e.approver_name ?? "",
    approverId: e.approver_id ?? null,
    subject: e.subject ?? "",
    subjectId: e.subject_id ?? null,
    subjectType: e.subject_type ?? null,
    before: e.before_value ?? null,
    after: e.after_value ?? null,
    reason: e.reason ?? null,
    valuePct: e.value_pct ?? null,
    severity: e.severity ?? "normal",
    link: e.link ?? null,
    refId: e.ref_id,
  };
  row.details = detailText(row, "ar");
  // Legacy void payloads packed original+reason into detail; keep reading them.
  if (row.type === "void" && String(e.detail ?? "").startsWith("void ·")) {
    row.details = voidDetail(e.detail, "ar");
  }
  if (row.type === "supplier_return" && String(e.detail ?? "").includes(" · ")) {
    row.details = supplierReturnDetail(e.detail, "ar");
  }
  if (row.type === "shift" && String(e.detail ?? "").startsWith("closed variance=")) {
    row.details = shiftDetail(e.detail, "ar");
  }
  return row;
}

export function activityPageFromApi(payload) {
  const items = Array.isArray(payload?.items) ? payload.items : [];
  return { rows: items.map(activityFromApi), next: payload?.next_cursor ?? null };
}

/** Screen filters -> the query string. An empty filter is simply left out. */
export function activityQuery({
  term = "", type = "", kinds = "", employeeId = "", from = "", to = "",
  exceptionsOnly = false, amountMin = "", amountMax = "", cursor = "",
} = {}) {
  const p = new URLSearchParams({ limit: String(ACTIVITY_PAGE) });
  const t = term.trim();
  if (t) p.set("q", t);
  const k = kinds || type;
  if (k) p.set("kinds", k);
  if (employeeId) p.set("actor_id", employeeId);
  if (from) p.set("date_from", from);
  if (to) p.set("date_to", to);
  if (exceptionsOnly) p.set("exceptions_only", "true");
  if (amountMin !== "" && amountMin != null) p.set("amount_min", String(amountMin));
  if (amountMax !== "" && amountMax != null) p.set("amount_max", String(amountMax));
  if (cursor) p.set("cursor", cursor);
  return p.toString();
}

/** Date presets in the merchant's local day (the server resolves the zone window). */
export function presetRange(preset, today = new Date()) {
  const iso = (d) => {
    const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  };
  const shift = (days) => {
    const d = new Date(today);
    d.setDate(d.getDate() + days);
    return d;
  };
  switch (preset) {
    case "today": return { from: iso(today), to: iso(today) };
    case "yesterday": return { from: iso(shift(-1)), to: iso(shift(-1)) };
    case "week": return { from: iso(shift(-6)), to: iso(today) };
    case "month": return { from: iso(new Date(today.getFullYear(), today.getMonth(), 1)), to: iso(today) };
    default: return { from: "", to: "" };
  }
}

/** Group loaded rows by local day, newest first, with the day's exception subtotal. */
export function groupByDay(rows) {
  const groups = [];
  const byDay = new Map();
  for (const r of rows) {
    const day = String(r.date ?? "").slice(0, 10);
    if (!byDay.has(day)) {
      const g = { day, rows: [], exceptions: 0 };
      byDay.set(day, g);
      groups.push(g);
    }
    const g = byDay.get(day);
    g.rows.push(r);
    if (r.severity === "exception") g.exceptions += 1;
  }
  return groups;
}

/** Employees seen in the loaded rows, as {id, name}. Rows with no actor are skipped. */
export function employeesIn(rows) {
  const seen = new Map();
  for (const r of rows) if (r.employeeId && r.employee) seen.set(r.employeeId, r.employee);
  return [...seen].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, "ar"));
}
