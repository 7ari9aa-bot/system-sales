/**
 * Shared approval-payload rendering (AI.jsx + ChannelChat.jsx).
 *
 * An approval's payload is a machine record — ids, codes, amounts. The old
 * render dumped it as JSON, so a reviewer saw raw UUIDs and quoted keys and
 * had to guess what the approval was about. Render it as a key/value list
 * instead:
 * - known keys are translated (customer_id → العميل, amount → المبلغ, …);
 * - unknown keys are humanised (snake_case → readable words), never raw;
 * - amount keys are currency-formatted;
 * - action / risk_level / entity_type values are translated via i18n keys;
 * - nested objects render as a key:value sub-list, never JSON.stringify;
 * - a row whose value is a bare UUID is dropped entirely — the id is an
 *   internal pointer, not something a human decides on (the action and
 *   entity lines above already say what the item is).
 *
 * `t` is the caller's translator (useT()); without one, labels fall back to
 * humanised English.
 */
import { formatCurrency } from "@/lib/regional";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const UUID_ANYWHERE_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

const KEY_LABEL_KEYS = {
  customer_id: "ai.approvals.payload.customer",
  amount: "ai.approvals.payload.amount",
  amount_egp: "ai.approvals.payload.amount",
  order_id: "ai.approvals.payload.order",
  product_id: "ai.approvals.payload.product",
  quantity: "ai.approvals.payload.quantity",
  reason: "ai.approvals.payload.reason",
  discount: "ai.approvals.payload.discount",
};

const AMOUNT_KEYS = new Set([
  "amount",
  "amount_egp",
  "total",
  "total_egp",
  "discount_amount",
  "price",
  "price_egp",
]);

export function humanizeKey(key) {
  return String(key)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function translate(t, key, fallback) {
  return typeof t === "function" ? t(key, fallback) : fallback;
}

function keyLabel(t, key) {
  const labelKey = KEY_LABEL_KEYS[key];
  return labelKey ? translate(t, labelKey, humanizeKey(key)) : humanizeKey(key);
}

function redactUuids(text) {
  return String(text).replace(UUID_ANYWHERE_RE, "…");
}

function formatAmount(value) {
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  try {
    return formatCurrency(n, false, "EGP");
  } catch {
    return String(value);
  }
}

function scalarDisplay(t, key, value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number" || typeof value === "boolean") {
    return AMOUNT_KEYS.has(key) && typeof value === "number" ? formatAmount(value) : String(value);
  }
  if (typeof value === "string") {
    if (UUID_RE.test(value)) return null; // bare UUID: drop the row
    if (key === "risk_level") return translate(t, `ai.approvals.risk.${value}`, humanizeKey(value));
    if (key === "entity_type") return translate(t, `ai.approvals.entity.${value}`, humanizeKey(value));
    if (key === "action") return translate(t, `ai.approvals.action.${value}`, humanizeKey(value));
    if (AMOUNT_KEYS.has(key) && /^-?\d+(\.\d+)?$/.test(value.trim())) return formatAmount(value);
    return redactUuids(value);
  }
  return null;
}

/**
 * One payload as renderable rows: [{ key, label, display, children }].
 * `children` is present (and `display` is null) for a nested object, so the
 * caller renders a key:value sub-list instead of JSON.
 */
export function approvalPayloadLines(payload, t) {
  if (!payload || typeof payload !== "object") return [];
  const rows = [];
  for (const [key, value] of Object.entries(payload)) {
    if (typeof value === "string" && UUID_RE.test(value)) continue; // bare UUID: drop
    if (value !== null && typeof value === "object") {
      if (Array.isArray(value)) {
        const parts = value.map((item) =>
          item !== null && typeof item === "object"
            ? redactUuids(JSON.stringify(item))
            : scalarDisplay(t, key, item) ?? "—",
        );
        rows.push({ key, label: keyLabel(t, key), display: parts.join("، "), children: null });
      } else if (Object.keys(value).length === 0) {
        rows.push({ key, label: keyLabel(t, key), display: "—", children: null });
      } else {
        // Nested object: one sub-list level; anything deeper stays redacted JSON.
        const children = Object.entries(value)
          .filter(([, v]) => !(typeof v === "string" && UUID_RE.test(v)))
          .map(([k2, v2]) => {
            if (v2 !== null && typeof v2 === "object") {
              return { key: k2, label: keyLabel(t, k2), display: redactUuids(JSON.stringify(v2)) };
            }
            return { key: k2, label: keyLabel(t, k2), display: scalarDisplay(t, k2, v2) ?? "—" };
          });
        rows.push({ key, label: keyLabel(t, key), display: null, children });
      }
      continue;
    }
    const display = scalarDisplay(t, key, value);
    if (display === null) continue; // bare UUID: drop the row
    rows.push({ key, label: keyLabel(t, key), display, children: null });
  }
  return rows;
}

/** The risk/entity line above the payload, translated the same way. */
export function approvalRiskLabel(t, riskLevel) {
  if (!riskLevel) return "";
  return translate(t, `ai.approvals.risk.${riskLevel}`, humanizeKey(riskLevel));
}

export function approvalEntityLabel(t, entityType) {
  if (!entityType) return "";
  return translate(t, `ai.approvals.entity.${entityType}`, humanizeKey(entityType));
}

export function approvalActionLabel(t, action) {
  if (!action) return "";
  return translate(t, `ai.approvals.action.${action}`, humanizeKey(action));
}

// B-43: the approval action arrives as an English machine sentence/tool
// name ("Apply a 10% discount", "apply_discount"). Show the owner a plain
// Arabic sentence for the known action families; unknown actions are
// humanised, never printed raw.
const ACTION_FAMILIES = [
  [/discount/i, "تطبيق خصم", "Apply a discount"],
  [/refund/i, "تنفيذ استرداد مبلغ", "Issue a refund"],
  [/cancel.*order|order.*cancel/i, "إلغاء طلب", "Cancel an order"],
  [/delete|remove/i, "حذف بيانات", "Delete data"],
  [/send.*message|message.*send|reply/i, "إرسال رسالة للعميل", "Send a customer message"],
  [/price/i, "تعديل سعر", "Change a price"],
  [/payment|charge/i, "تنفيذ عملية دفع", "Run a payment"],
  [/order/i, "تنفيذ إجراء على طلب", "Act on an order"],
];

export function approvalActionSentence(action, lang = "ar") {
  const raw = String(action || "").trim();
  if (!raw) return lang === "ar" ? "إجراء يحتاج موافقتك" : "An action needs your approval";
  for (const [pattern, ar, en] of ACTION_FAMILIES) {
    if (pattern.test(raw)) {
      const percent = raw.match(/(\d+(?:\.\d+)?)\s*%/);
      const base = lang === "ar" ? ar : en;
      return percent ? `${base} ${percent[1]}%` : base;
    }
  }
  return humanizeKey(raw.replace(/\s+/g, "_"));
}
