// Edit an existing product against the backend: read it into the form's shape, and turn the form back into
// the SMALLEST set of backend calls. Pure functions, so they are tested without a network.

import { toWire } from "./money";
import { materialText } from "@/cashier/lib/material";
import { optionAxis3 } from "./catalogAdapter";

const text = (v) => String(v ?? "").trim();

/**
 * The `option_values` a row now carries, or null when nothing changed.
 * Only the changed key is written, and the untouched ones are kept, so
 * changing a size never wipes the colour — and changing the third axis
 * (G12) never wipes either. The third axis rides under the merchant's own
 * key (e.g. "الطول"); when the axis itself is renamed, the old key is
 * dropped by writing the new one — the backend reads whatever is neither
 * size nor colour as the third axis.
 */
function optionPatch(row, old) {
  const nextColor = text(row.color);
  const nextSize = text(row.size);
  const nextThird = text(row.third);
  const nextAxis = text(row.thirdAxis);
  const oldThird = text(old.third);
  const oldAxis = text(old.thirdAxis);
  const colorChanged = nextColor !== text(old.color);
  const sizeChanged = nextSize !== text(old.size);
  const thirdChanged = nextThird !== oldThird || nextAxis !== oldAxis;
  if (!colorChanged && !sizeChanged && !thirdChanged) return null;
  const patch = {
    ...(colorChanged ? { color: nextColor } : { color: text(old.color) }),
    ...(sizeChanged ? { size: nextSize } : { size: text(old.size) }),
  };
  if (nextAxis && nextThird) patch[nextAxis] = nextThird;
  else if (oldAxis && oldThird) patch[oldAxis] = oldThird;
  return patch;
}

/** A backend product (with its variants and barcodes) as the editor form's `product`. */
/**
 * Real on-hand per variant, summed across warehouses, from /pos/stock rows.
 * Only the wanted variants are kept. Reserved units are still on the shelf,
 * so they count toward عدد القطع (the inventory total), unlike the till's
 * sellable figure.
 */
export function stockByVariantFromRows(rows, variantIds) {
  const wanted = new Set(variantIds ?? []);
  const out = {};
  for (const id of wanted) out[id] = 0;
  for (const row of rows ?? []) {
    if (wanted.has(row?.variant_id)) out[row.variant_id] += Number(row.on_hand) || 0;
  }
  return out;
}

export function productToForm(
  product,
  identifiersByVariant = {},
  identifierIdsByVariant = {},
  reorderByVariant = {},
  stockByVariant = null,
) {
  const variants = (product.variants ?? []).map((v) => ({
    id: v.id,
    sku: v.sku ?? "",
    ...optionAxis3(v.option_values),
    sellPrice: v.price == null ? "" : String(v.price),
    barcode: identifiersByVariant[v.id] ?? "",
    // The stored code's own id, so correcting it can replace that row instead of piling a second one on.
    barcodeId: identifierIdsByVariant[v.id] ?? "",
    isActive: v.is_active !== false,
    unitCost: v.unit_cost != null ? String(v.unit_cost) : "",
    // حد التنبيه بيتحمّل مع التركيبة: من غيره الشاشة كانت بتفتح على صفر وتحفظ صفر.
    reorderLevel: String(reorderByVariant[v.id] ?? 0),
    // الرصيد الحالي للتركيبة: the stock read summed across warehouses when
    // it succeeded, else the server read-model's per-variant stock, else
    // null = unknown — never a made-up 0 (عدد القطع showed 0 for a
    // stocked product; review team 2 + UX pass part 2, finding 5).
    stock: stockByVariant ? Number(stockByVariant[v.id] ?? 0) : (v.stock ?? null),
  }));
  const uniq = (xs) => [...new Set(xs.filter(Boolean))];
  const firstCost = variants.find((v) => v.unitCost !== "")?.unitCost;
  const cost = firstCost ?? (product.unit_cost != null ? String(product.unit_cost) : (product.unitCost ?? ""));
  // The backend product carries no top-level price — the variants do. The edit
  // form's model price (ProductForm initialises it from product.sellPrice, and
  // canSaveSingle needs it > 0) is the first priced variant: the default the
  // combinations were generated from. Without this the edit page opened with
  // an empty price field and a disabled Save on a correctly priced product
  // (sweep-D b), even though every row carried 450.
  const firstPrice = variants.find((v) => v.sellPrice !== "")?.sellPrice;
  const sellPrice = firstPrice ?? "";
  // The third axis (G12) is one name for the whole product; its values are
  // the distinct thirds of its variants.
  const thirdAxis = variants.find((v) => v.thirdAxis)?.thirdAxis ?? "";
  return {
    id: product.id,
    name: product.title ?? "",
    description: product.description ?? "",
    categoryId: product.category_id ?? "",
    brandId: product.brand_id ?? "",
    season: product.season ?? "",
    material: materialText(product.material),
    targetGender: product.attributes?.gender ?? product.targetGender ?? product.gender ?? "",
    unitCost: cost,
    // A recorded cost belongs to the books (moving average from receipts);
    // the form shows it but must not silently pretend to change it.
    costLocked: cost !== "",
    sellPrice,
    attributes: product.attributes || {},
    sku: variants[0]?.sku ?? "",
    colors: uniq(variants.map((v) => v.color)),
    sizes: uniq(variants.map((v) => v.size)),
    thirdAxis,
    thirds: uniq(variants.map((v) => v.third)),
    variants,
    images: product.images ?? [],
  };
}

/**
 * The calls an edit needs. `before` is the form's shape from productToForm; `after` is what the user submitted.
 * Only what changed is sent. Rows without an `id` are new combinations.
 */
export function planProductEdit(before, after) {
  const product = {};
  if (text(after.name) !== text(before.name)) product.title = text(after.name);
  if (text(after.description) !== text(before.description)) product.description = text(after.description) || null;
  if ((after.categoryId || "") !== (before.categoryId || "")) product.category_id = after.categoryId || null;
  if ((after.brandId || "") !== (before.brandId || "")) product.brand_id = after.brandId || null;
  if (text(after.season) !== text(before.season)) product.season = text(after.season) || null;
  // الخامة بتتقارن وتتبعت بعد التشذيب: الفاضي بيتبعت null (يمسح الخامة)، والنص "null" مش خامة.
  if (materialText(after.material) !== materialText(before.material)) product.material = materialText(after.material) || null;
  // الفئة المستهدفة (الجنس) بتتحفظ في attributes.gender
  const nextGender = text(after.targetGender);
  const prevGender = text(before.targetGender);
  if (nextGender !== prevGender) {
    product.attributes = {
      ...(before.attributes || {}),
      gender: nextGender || null,
    };
  }

  const byId = new Map(before.variants.map((v) => [v.id, v]));
  const variantPatches = [];
  const newVariants = [];
  const newBarcodes = [];
  const deactivations = [];
  const reorderChanges = [];
  const costChanges = [];
  // A cost typed at model level for combinations that have NONE recorded is
  // recorded for each of them; a combination that already carries a cost
  // keeps it (the average is the books', see POST /inventory/costs/set).
  const typedCost = text(after.unitCost);
  if (typedCost && typedCost !== text(before.unitCost) && Number(typedCost) >= 0) {
    for (const old of before.variants) {
      if (old.id && text(old.unitCost) === "") costChanges.push({ id: old.id, unitCost: typedCost });
    }
  }
  for (const row of after.variants) {
    if (!row.id || !byId.has(row.id)) {
      newVariants.push(row);
      continue;
    }
    const old = byId.get(row.id);
    const patch = {};
    if (text(row.sku) !== text(old.sku)) patch.sku = text(row.sku);
    if (String(row.sellPrice) !== String(old.sellPrice)) patch.price = toWire(row.sellPrice);
    // اللون والمقاس جزء من هوية التركيبة: من غيرهم كان تغييرهما بيضيع عند الحفظ.
    const options = optionPatch(row, old);
    if (options) patch.option_values = options;
    if (Object.keys(patch).length) variantPatches.push({ id: row.id, patch });
    const nextLevel = Number(row.reorderLevel ?? 0);
    const oldLevel = Number(old.reorderLevel ?? 0);
    if (Number.isFinite(nextLevel) && nextLevel >= 0 && nextLevel !== oldLevel) {
      reorderChanges.push({ id: row.id, level: nextLevel });
    }
    if (text(row.barcode) && text(row.barcode) !== text(old.barcode)) {
      // A variant that already carries a code is being corrected: the old row goes once the new one is filed.
      newBarcodes.push({ variantId: row.id, value: text(row.barcode), ...(old.barcodeId ? { replacesId: old.barcodeId } : {}) });
    }
  }
  // تركيبة اتشالت من المصفوفة: بتتعطّل، مش بتتحذف — تاريخ مبيعاتها وحركاتها بيفضل في مكانه.
  const keptIds = new Set(after.variants.map((r) => r.id).filter(Boolean));
  for (const v of before.variants) {
    if (v.id && !keptIds.has(v.id) && v.isActive !== false) deactivations.push(v.id);
  }
  const empty =
    !Object.keys(product).length &&
    !variantPatches.length &&
    !newVariants.length &&
    !newBarcodes.length &&
    !deactivations.length &&
    !reorderChanges.length &&
    !costChanges.length;
  return { product, variantPatches, newVariants, newBarcodes, deactivations, reorderChanges, costChanges, empty };
}

/**
 * What a failed product load means. Only a 404 says the product is gone: a 503 right after a deploy, a
 * dropped connection or a 500 must never read as "the product was deleted" to the owner.
 */
export function editLoadProblem(error) {
  const status = error?.status;
  if (status === 404) return "missing";
  if (status === 401 || status === 403) return "forbidden";
  return "temporary";
}

/** Retry only a temporary failure, and only a few times: a missing product or a refusal will not change. */
export function shouldRetryEditLoad(failureCount, error) {
  return editLoadProblem(error) === "temporary" && failureCount < 3;
}
