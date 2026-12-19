/**
 * Backend stock rows -> what the inventory screens print. The server already decided everything
 * that is a RULE (the status, the totals, the value of the shelf); this file only renames and types.
 *
 * Two traps are handled here on purpose:
 *  - MONEY arrives as TEXT ("40.50"). It is parsed once, here, and never summed on the client: the
 *    totals come from /pos/stock/summary, which covers EVERY variant, not just the loaded page.
 *  - An UNKNOWN cost is `null`, not 0. A zero would value the shelf at nothing and make every margin
 *    look like 100%. It stays null all the way to the cell, which prints "غير معروفة".
 */
import { materialText } from "@/cashier/lib/material";
import { fetchAllStock } from "./sessionCatalog";
import { COLOR_KEYS, SIZE_KEYS, optionAxis } from "./catalogAdapter";

/** The page size the screen asks for. One shop first: 1000 is the server's ceiling. */
export const STOCK_LIMIT = 1000;

const STATUSES = ["in", "low", "out"];

function amount(text) {
  if (text === null || text === undefined) return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

/** "اللون / المقاس" from the variant's options. Unknown option keys are kept, not dropped. */
function describeOptions(options) {
  const { color, size } = optionAxis(options);
  const o = options && typeof options === "object" ? options : {};
  // Anything that is not a colour/size spelling is a further axis of its own: it stays
  // tellable apart on screen instead of being folded into the size slot.
  const axisKeys = new Set([...SIZE_KEYS, ...COLOR_KEYS]);
  const extra = Object.entries(o)
    .filter(([k]) => !axisKeys.has(k))
    .map(([, v]) => String(v))
    .filter(Boolean);
  return { color, size, extra };
}

export function stockRowFromApi(raw) {
  const { color, size, extra } = describeOptions(raw.options);
  const status = STATUSES.includes(raw.status) ? raw.status : "in";
  return {
    id: raw.variant_id,
    productId: raw.product_id,
    productName: raw.product_title,
    category: raw.category ?? "",
    categoryId: raw.category_id ?? null,
    brandId: raw.brand_id ?? null,
    season: raw.season ?? "",
    material: materialText(raw.material),
    sku: raw.sku ?? "",
    barcode: raw.barcode ?? "",
    color,
    // A variant with an option other than colour/size still has to be tellable apart on screen.
    size: [size, ...extra].filter(Boolean).join(" / "),
    sellPrice: amount(raw.price) ?? 0,
    buyPrice: amount(raw.avg_cost), // null = unknown
    costKnown: raw.avg_cost !== null && raw.avg_cost !== undefined,
    stock: Number(raw.on_hand) || 0,
    reserved: Number(raw.reserved) || 0,
    // اللي التل يقدر يبيعه فعلًا: الرصيد على الرف ناقص المحجوز لطلبات مفتوحة. الخادم بيبعته،
    // وللقايمة القديمة (بلا الحقل) بنحسبه بنفس القاعدة عشان الشاشة ما تقرا رصيد مش متاح.
    available:
      raw.available !== null && raw.available !== undefined
        ? Number(raw.available) || 0
        : Math.max(0, (Number(raw.on_hand) || 0) - (Number(raw.reserved) || 0)),
    // «وارد»: on its way to this shelf (in-transit transfers + open purchase
    // orders). The server scopes it to the picked branch; absent on an old
    // payload it reads as 0, never as shelf stock.
    incoming: Number(raw.incoming) || 0,
    incomingTransfers: Number(raw.incoming_transfers) || 0,
    incomingPurchases: Number(raw.incoming_purchases) || 0,
    threshold: Number(raw.reorder_level) || 0, // 0 = no alert configured
    status,
    costValue: amount(raw.stock_cost_value),
    retailValue: amount(raw.stock_retail_value) ?? 0,
  };
}

export function stockSummaryFromApi(raw) {
  return {
    variants: Number(raw?.variants) || 0,
    pieces: Number(raw?.pieces) || 0,
    out: Number(raw?.out) || 0,
    low: Number(raw?.low) || 0,
    alerts: Number(raw?.alerts) || 0,
    incoming: Number(raw?.incoming) || 0,
    costValue: amount(raw?.cost_value) ?? 0,
    retailValue: amount(raw?.retail_value) ?? 0,
    unknownCost: Number(raw?.unknown_cost_variants) || 0,
  };
}

/**
 * Query string for GET /pos/stock. Empty filters are left out; the server rejects a bad status.
 *
 * `warehouseId` scopes the quantities to ONE branch. Left out, every warehouse is summed: right for
 * a shop with a single branch, and the chain total (not this branch's shelf) the moment there are two.
 */
export function stockQuery({ term = "", categoryId = "", brandId = "", season = "", material = "", size = "", color = "", status = "", warehouseId = "", offset = 0, limit = STOCK_LIMIT } = {}) {
  const p = new URLSearchParams();
  if (term.trim()) p.set("term", term.trim());
  if (categoryId) p.set("category_id", categoryId);
  if (brandId) p.set("brand_id", brandId);
  if (warehouseId) p.set("warehouse_id", warehouseId);
  if (season.trim()) p.set("season", season.trim());
  // الخامة بتتبعت مشذّبة، والفاضية (أو النص "null") مش بتتبعت: "كل الخامات" يعني مفيش فلتر.
  if (materialText(material)) p.set("material", materialText(material));
  // المقاس واللون محورين في option_values، والـAPI بيطابقهم بأي تسمية كتبها المحل (size/مقاس،
  // color/لون) بـtrim وcaseless. الفاضي مش بيتبعت: «كل المقاسات» يعني مفيش فلتر.
  if (String(size).trim()) p.set("size", String(size).trim());
  if (String(color).trim()) p.set("color", String(color).trim());
  if (STATUSES.includes(status)) p.set("status", status);
  p.set("limit", String(limit));
  if (offset) p.set("offset", String(offset));
  return p.toString();
}

/**
 * EVERY row matching the filters, page by page.
 *
 * `GET /pos/stock` caps a page at 1,000 (default 500), and the grid, the CSV export, the labels and
 * the stocktake sheet all read this one list. Asking for a single page meant a shop past that count
 * silently lost the tail of its stock: pieces missing from the grid, labels that could never be
 * printed, and a stocktake sheet that could not count what it never saw. The last page is the first
 * one shorter than a page, because the endpoint returns no total.
 */
export async function fetchStockRows(filters, fetchPage) {
  return fetchAllStock((offset, limit) => fetchPage(stockQuery({ ...(filters ?? {}), offset, limit })));
}

/** A cell for a cost that may be unknown. */
export function costLabel(value, format) {
  return value === null || value === undefined ? "غير معروفة" : format(value);
}

/**
 * The seasons a shop has actually used, for the season filter: each once, in the owner's own
 * spelling (the first one seen), sorted so the list does not jump around. SS26 and ss26 are one
 * season, because the server matches them as one.
 */
export function seasonChoices(rows) {
  const seen = new Map();
  for (const row of rows ?? []) {
    const name = String(row?.season ?? "").trim();
    if (name && !seen.has(name.toLowerCase())) seen.set(name.toLowerCase(), name);
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b, "ar"));
}


/**
 * The materials a shop has actually used, for the material filter and the product form's
 * suggestions: each once, in the owner's own spelling (the first one seen), sorted so the list does
 * not jump around. "Cotton" and "cotton" are one material, because the server matches them as one.
 * Blank text and the literal "null" are not materials and never appear.
 */
export function materialChoices(rows) {
  const seen = new Map();
  for (const row of rows ?? []) {
    const name = materialText(row?.material);
    if (name && !seen.has(name.toLowerCase())) seen.set(name.toLowerCase(), name);
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b, "ar"));
}
