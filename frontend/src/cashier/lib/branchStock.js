/**
 * Branch stock screens (warehouses / transfers / replenishment): the shared
 * vocabulary and the colour×size matrix grouping, kept pure so it is testable
 * without a browser. The server decides every rule (levels, surplus,
 * in-transit); this file only names and groups what it answered.
 */
import { sizeRank } from "./variantPicker";

/** Transfer lifecycle in the merchant's words. «في الطريق» is the state the
 *  goods are in between shipping and receiving — neither shelf holds them. */
export function transferStatusLabel(status, translate) {
  const t = translate ?? ((_key, fallback) => fallback);
  switch (status) {
    case "draft": return t("cashier.branch.statusDraft", "مسودة");
    case "approved": return t("cashier.branch.statusApproved", "معتمد");
    case "picking": return t("cashier.branch.statusPicking", "جارٍ التجهيز");
    case "packed": return t("cashier.branch.statusPacked", "مغلّف");
    case "in_transit": return t("cashier.branch.statusInTransit", "في الطريق");
    case "partially_received": return t("cashier.branch.statusPartiallyReceived", "استُلم جزئيًا");
    case "completed": return t("cashier.branch.statusCompleted", "اكتمل");
    case "cancelled": return t("cashier.branch.statusCancelled", "ملغي");
    case "exception": return t("cashier.branch.statusException", "اكتمل مع ملاحظة");
    default: return status ?? "—";
  }
}

/** Which actions a transfer honestly offers in each state (the server
 *  refuses the rest; the screen simply does not draw a dead button). */
export function transferActions(status) {
  return {
    approve: status === "draft",
    ship: ["draft", "approved", "picking", "packed", "in_transit", "partially_received"].includes(
      status,
    ),
    receive: ["in_transit", "partially_received"].includes(status),
    cancel: ["draft", "approved", "picking", "packed"].includes(status),
  };
}

/**
 * Group variant rows (stock rows or transfer lines) into one matrix per
 * product+colour: sizes across, each cell carrying its row. Sizes sort the
 * way the size run reads (XS..XXL, then numeric), never alphabetically.
 */
export function colourSizeMatrix(rows, { sizeOf, colourOf, productOf, productIdOf, translate }) {
  const t = translate ?? ((_key, fallback) => fallback);
  const groups = new Map();
  for (const row of rows ?? []) {
    const product = productOf(row) || t("cashier.branch.unnamedItem", "صنف بلا اسم");
    const colour = colourOf(row) || "";
    // Key by product IDENTITY when the row carries one: two models sharing
    // a title are two models, and merging them hid one model's sizes.
    const key = `${productIdOf?.(row) || product}::${colour}`;
    if (!groups.has(key)) {
      groups.set(key, { key, product, colour, sizes: new Map() });
    }
    const oneSize = t("cashier.branch.oneSize", "مقاس واحد");
    const size = String(sizeOf(row) || oneSize).trim() || oneSize;
    const group = groups.get(key);
    if (!group.sizes.has(size)) group.sizes.set(size, []);
    group.sizes.get(size).push(row);
  }
  return [...groups.values()].map((group) => ({
    ...group,
    sortedSizes: [...group.sizes.keys()].sort((a, b) => {
      const [ra, rb] = [sizeRank(a), sizeRank(b)];
      return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
    }),
  }));
}

/** The arithmetic behind a suggestion, as short honest lines for the merchant. */
export function suggestionReasonLines(reason, translate) {
  const t = translate ?? ((_key, vars) =>
    typeof vars === "string"
      ? vars
      : vars._fallback.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? `{${k}}`)));
  if (!reason || typeof reason !== "object") return [];
  const lines = [];
  const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : null);
  const projected = num(reason.projected_stock);
  const level = num(reason.min_stock);
  if (projected !== null && level !== null) {
    lines.push(t("cashier.branch.reasonProjected", { projected, level, _fallback: "المتوقع بعد الوارد {projected} وحد إعادة الطلب {level}" }));
  }
  const incoming =
    (num(reason.incoming_transfers) ?? 0) + (num(reason.incoming_purchases) ?? 0);
  if (incoming > 0) lines.push(t("cashier.branch.reasonIncoming", { incoming, _fallback: "وارد في الطريق {incoming}" }));
  const pending =
    (num(reason.pending_transfers) ?? 0) + (num(reason.pending_purchases) ?? 0);
  if (pending > 0) lines.push(t("cashier.branch.reasonPending", { pending, _fallback: "محجوز بمستند لم يُشحن بعد {pending}" }));
  const target = num(reason.target_stock);
  if (target !== null) lines.push(t("cashier.branch.reasonTarget", { target, _fallback: "الهدف بعد التموين {target}" }));
  if (reason.level_source === "branch_policy") lines.push(t("cashier.branch.levelBranchPolicy", "الحد من سياسة هذا الفرع"));
  else if (reason.level_source === "variant") lines.push(t("cashier.branch.levelVariant", "الحد من إعداد المقاس"));
  else if (reason.level_source === "shop_default") lines.push(t("cashier.branch.levelShopDefault", "الحد الافتراضي للمتجر"));
  return lines;
}

/**
 * The partial ship/receive lines for ONE transfer from the quantity map.
 * Quantities are keyed `${transferId}:${lineId}`: a quantity typed on one
 * transfer must never enable — or worse, empty-line — another transfer's
 * partial action, because an empty lines payload means "ship/receive
 * EVERYTHING" to the server. Only whole positive quantities survive.
 */
export function partialTransferLines(transfer, quantities, { condition } = {}) {
  return (transfer?.lines ?? [])
    .map((line) => {
      const qty = Math.floor(Number(quantities?.[`${transfer.id}:${line.id}`]) || 0);
      const out = { variant_id: line.variant_id, quantity: qty };
      if (condition) out.condition = condition;
      return out;
    })
    .filter((line) => line.quantity > 0);
}

/** Whole units only, never above what the shelf can actually give. */
export function clampQuantity(value, max) {
  const qty = Math.floor(Number(value) || 0);
  if (qty <= 0) return "";
  const cap = Math.floor(Number(max) || 0);
  return String(cap > 0 ? Math.min(qty, cap) : qty);
}
