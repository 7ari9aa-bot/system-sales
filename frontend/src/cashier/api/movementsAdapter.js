// Stock ledger rows (GET /inventory/movements) -> what the movements screens show.
//
// The ledger mixes two different things, and showing both as "in/out" would mislead:
//  * PHYSICAL movements change on_hand (purchase, sale, return, adjustment, supplier return ...).
//  * AVAILABILITY rows (reservation hold / release) only move `reserved`; no goods moved.
// And a stocktake `adjust` row stores the NEW COUNT in `quantity`, not a difference, so its real
// effect is balance_after minus the previous balance of the same variant+warehouse.

export const AVAILABILITY_REASONS = new Set(["reservation", "reservation_release"]);

export const REASON_LABEL = {
  purchase: "شراء",
  sale: "بيع",
  return: "مرتجع عميل",
  adjustment: "تسوية جرد",
  supplier_return: "مرتجع لمورد",
  supplier_return_reversal: "إلغاء مرتجع مورد",
  transfer_in: "تحويل وارد",
  transfer_out: "تحويل صادر",
  damage: "تالف",
  reservation: "حجز",
  reservation_release: "فك حجز",
};

export const reasonLabel = (reason) => REASON_LABEL[reason] ?? reason ?? "—";

export const isPhysical = (row) => !AVAILABILITY_REASONS.has(row.reason);

/**
 * Map ledger rows (newest first, as the server returns them) to screen rows.
 * `in`/`out` are the signed effect on on_hand; for `adjust` it is derived from the neighbouring row of
 * the same variant+warehouse. When that earlier row is not in the loaded window the effect is unknown
 * (null), never guessed.
 */
export function movementsFromApi(raw) {
  const list = Array.isArray(raw) ? raw : [];
  const physical = list.filter(isPhysical);
  const previousBalance = new Map(); // row id -> balance_after of the older row of the same stock position
  const lastSeen = new Map();
  for (let i = physical.length - 1; i >= 0; i--) {
    const m = physical[i];
    const key = `${m.variant_id}|${m.warehouse_id}`;
    previousBalance.set(m.id, lastSeen.has(key) ? lastSeen.get(key) : null);
    lastSeen.set(key, m.balance_after);
  }

  return list.map((m) => {
    const availability = !isPhysical(m);
    let delta = null;
    if (availability) delta = 0;
    else if (m.direction === "in") delta = Number(m.quantity);
    else if (m.direction === "out") delta = -Number(m.quantity);
    else if (m.direction === "adjust") {
      const before = previousBalance.get(m.id);
      delta = before === null || before === undefined ? null : Number(m.balance_after) - Number(before);
    }
    return {
      id: m.id,
      variantId: m.variant_id,
      warehouseId: m.warehouse_id,
      date: m.created_at,
      reason: m.reason,
      label: reasonLabel(m.reason),
      availabilityOnly: availability,
      delta, // signed change of on_hand; 0 for a reservation row; null = not derivable from the window
      qtyIn: delta !== null && delta > 0 ? delta : 0,
      qtyOut: delta !== null && delta < 0 ? -delta : 0,
      isCount: m.direction === "adjust",
      counted: m.direction === "adjust" ? Number(m.quantity) : null,
      balance: availability ? null : Number(m.balance_after),
      docType: m.reference_type ?? null,
      docId: m.reference_id ?? null,
      // Who made it. null = unknown (rows from before this was recorded, or a system action);
      // never a guess, and never the logged-in user's name.
      staff: m.actor_name || null,
    };
  });
}

/** Query string for the ledger of one variant, or one page of the whole ledger. */
export function movementsQuery({ variantId, reason, warehouseId, limit = 200, offset = 0 } = {}) {
  const q = new URLSearchParams();
  if (variantId) q.set("variant_id", variantId);
  if (warehouseId) q.set("warehouse_id", warehouseId);
  if (reason && reason in REASON_LABEL) q.set("reason", reason);
  q.set("limit", String(Math.max(1, Math.min(Number(limit) || 200, 500))));
  if (offset) q.set("offset", String(Math.max(0, Number(offset) || 0)));
  return q.toString();
}

/** The page size the whole-ledger screen asks for. 500 is the server's ceiling. */
export const MOVEMENTS_PAGE = 500;

/** How many pages the ledger may be walked before we refuse to keep asking. */
export const MOVEMENTS_MAX_PAGES = 60;

/**
 * EVERY movement matching the filter, page by page.
 *
 * `GET /inventory/movements` returns one page and no total, and the movements screen searches,
 * date-filters, totals and exports what it holds. Asking for a single page meant a shop past that
 * count was told an older month held no movements at all, and its totals and CSV covered only the
 * newest page. `offset` is what makes the whole ledger reachable; the last page is the first one
 * shorter than a page, because the endpoint reports no count.
 */
export async function fetchAllMovements(fetchPage, { reason } = {}) {
  const all = [];
  for (let page = 0; page < MOVEMENTS_MAX_PAGES; page += 1) {
    const rows = await fetchPage(
      movementsQuery({ reason, limit: MOVEMENTS_PAGE, offset: page * MOVEMENTS_PAGE })
    );
    const list = Array.isArray(rows) ? rows : [];
    all.push(...list);
    if (list.length < MOVEMENTS_PAGE) return all;
  }
  throw new Error("سجل الحركات لا ينتهي. أبلغ الدعم الفني قبل الاعتماد على الأرقام.");
}

/**
 * Attach the product name, colour/size and SKU of each movement's variant. `variants` maps variant id to
 * a stock row (see stockRowFromApi). A variant that is no longer in the stock list (archived) keeps its
 * movement, labelled as unknown, instead of the row being dropped. Availability-only rows (a hold on
 * stock that did not move on_hand) are left out of the ledger screen: they are not stock movements.
 */
export function describeMovements(rows, variants) {
  return rows
    .filter((m) => !m.availabilityOnly)
    .map((m) => {
      const v = variants.get(m.variantId);
      return {
        ...m,
        productName: v?.productName ?? "منتج غير معروض",
        color: v?.color ?? "",
        size: v?.size ?? "",
        sku: v?.sku ?? "",
        doc: m.docId ? `${m.docType ?? ""} ${String(m.docId).slice(0, 8)}`.trim() : "—",
      };
    });
}

/** Ledger-wide totals for the stats strip. `docs` counts distinct source documents, not rows. */
export function movementTotals(rows) {
  return {
    in: rows.reduce((s, m) => s + (m.qtyIn || 0), 0),
    out: rows.reduce((s, m) => s + (m.qtyOut || 0), 0),
    docs: new Set(rows.filter((m) => m.docId).map((m) => m.docId)).size,
  };
}
