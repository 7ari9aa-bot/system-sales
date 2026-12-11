/**
 * Backend catalog + stock -> the variant shape the POS screen renders.
 *
 * Stock shown to the cashier = on_hand - reserved, summed across warehouses. The backend's
 * /quote does NOT check stock (only /sell does), so the screen must stop over-selling itself
 * instead of letting the cashier discover it at payment time.
 */
import { foldCode, foldedIncludes } from "@/cashier/lib/searchText";
import { parseMoney } from "./money";

const price = (wire) => parseMoney(wire).minor / 100;

/**
 * The spellings a variant's `option_values` may carry for each axis. The product form posts
 * English keys while the variant matrix writes the Arabic axis names ("المقاس"/"اللون"), so
 * reading one spelling only made every matrix variant lose its colour (and land its colour in
 * the size slot). The order is the backend's `catalog/apparel/matrix.py` order — Arabic first —
 * so a variant carrying both spellings reads the same axis on both sides; the upper-case
 * English forms and the bare nouns arrive from imports and shopkeepers' typing.
 */
export const SIZE_KEYS = ["المقاس", "مقاس", "size", "Size", "SIZE"];
export const COLOR_KEYS = ["اللون", "لون", "color", "colour", "Color", "Colour", "COLOR", "COLOUR"];

function axisValue(optionValues, keys) {
  const o = optionValues && typeof optionValues === "object" ? optionValues : {};
  // Keys arrive with stray whitespace from imports (" color "); match on the trimmed key.
  const lookup = {};
  for (const [k, v] of Object.entries(o)) lookup[String(k).trim()] = v;
  for (const key of keys) {
    const value = lookup[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (value !== null && value !== undefined && typeof value !== "string") {
      const text = String(value).trim();
      if (text) return text;
    }
  }
  return "";
}

/** { color, size } of a variant, whichever spelling its `option_values` use. */
export function optionAxis(optionValues) {
  return { color: axisValue(optionValues, COLOR_KEYS), size: axisValue(optionValues, SIZE_KEYS) };
}

/**
 * The third axis (G12): whatever `option_values` carries that is neither a
 * size nor a colour spelling — the merchant-named axis (length, fit, pack).
 * `third` is its value, `thirdAxis` its name; both "" on a two-axis variant.
 */
export function thirdAxisOf(optionValues) {
  const o = optionValues && typeof optionValues === "object" ? optionValues : {};
  const sizeKeys = new Set(SIZE_KEYS.map((k) => k.toLowerCase()));
  const colorKeys = new Set(COLOR_KEYS.map((k) => k.toLowerCase()));
  for (const [rawKey, value] of Object.entries(o)) {
    const key = String(rawKey).trim();
    if (!key || sizeKeys.has(key.toLowerCase()) || colorKeys.has(key.toLowerCase())) continue;
    const text = String(value ?? "").trim();
    if (text) return { third: text, thirdAxis: key };
  }
  return { third: "", thirdAxis: "" };
}

/** { color, size, third, thirdAxis } of a variant, whichever spelling its `option_values` use. */
export function optionAxis3(optionValues) {
  return { ...optionAxis(optionValues), ...thirdAxisOf(optionValues) };
}

export function available(balances, variantId) {
  const total = (balances ?? [])
    .filter((b) => b.variant_id === variantId)
    .reduce((sum, b) => sum + (Number(b.on_hand) || 0) - (Number(b.reserved) || 0), 0);
  return Math.max(0, total);
}

export function variantFromApi(product, variant, balances) {
  const { color, size, third, thirdAxis } = optionAxis3(variant.option_values);
  return {
    id: variant.id,
    productId: product.id,
    productName: product.title,
    sku: variant.sku,
    barcode: variant.barcode ?? "",
    color,
    size: size || variant.title || "",
    third,
    thirdAxis,
    brand: "",
    image: product.images?.[0]?.url ?? null,
    stock: available(balances, variant.id),
    sellPrice: price(variant.price),
    productStatus: product.status,
  };
}

export function buildCatalog(products, balances, statuses = ["active"]) {
  return (products ?? [])
    .filter((p) => statuses.includes(p.status))
    .flatMap((p) => (p.variants ?? []).filter((v) => v.is_active).map((v) => variantFromApi(p, v, balances)));
}

export function searchCatalog(catalog, term, limit = 20) {
  const q = String(term ?? "").trim();
  if (!q) return [];
  // Forgiving on Arabic spelling and digits ("احمر" finds "أحمر"); see lib/searchText.js.
  // Every typed word must match some field, so «قميص احمر» (name + colour)
  // finds the red variant instead of demanding the whole phrase in one field.
  const tokens = q.split(/\s+/).filter(Boolean);
  return catalog
    .filter((v) => {
      const fields = [v.productName, v.sku, v.barcode, v.color, v.size, v.third, v.brand];
      return tokens.every((token) => fields.some((f) => foldedIncludes(f ?? "", token)));
    })
    .slice(0, limit);
}

/**
 * What a typed or scanned term means at the till, when the backend scan did not answer.
 *
 * An EXACT code (barcode, then SKU, compared after the same folding the search uses) always wins
 * over a partial match, so a short code that is a piece of a longer one never selects two items.
 * Only when no code matches exactly does it fall back to a partial search. An item that matches
 * but has no stock says so ("soldout") instead of reading as "not found".
 * Returns { kind: "one" | "many" | "soldout" | "none", variant? }.
 */
export function resolveTypedCode(catalog, term) {
  const q = foldCode(String(term ?? ""));
  if (!q) return { kind: "none" };
  const sellable = (v) => Number(v.stock) > 0;
  for (const field of ["barcode", "sku"]) {
    const exact = (catalog ?? []).filter((v) => foldCode(v[field] ?? "") === q);
    if (exact.length === 0) continue;
    const inStock = exact.filter(sellable);
    if (inStock.length === 1) return { kind: "one", variant: inStock[0] };
    if (inStock.length > 1) return { kind: "many" };
    return { kind: "soldout", variant: exact[0] };
  }
  const partial = searchCatalog(catalog ?? [], term, 50);
  const inStock = partial.filter(sellable);
  if (inStock.length === 1) return { kind: "one", variant: inStock[0] };
  if (inStock.length > 1) return { kind: "many" };
  if (partial.length > 0) return { kind: "soldout", variant: partial[0] };
  return { kind: "none" };
}
