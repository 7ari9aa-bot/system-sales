/**
 * Label printing: group the stock list's variants into products, and turn a received purchase
 * invoice into per-variant label counts. Pure functions over what the backend returned; nothing here
 * invents a barcode, a price or a quantity.
 */

// A receipt can bring hundreds of one size; 99 silently truncated it.
// 999 is a sanity bound on a typo, not a business limit.
export const MAX_LABELS_PER_VARIANT = 999;

/** Stock rows (see stockRowFromApi) -> one row per product with its variants, for the labels table. */
export function labelProducts(stockRows) {
  const byProduct = new Map();
  for (const r of stockRows ?? []) {
    const key = r.productId ?? r.productName;
    if (!byProduct.has(key)) {
      byProduct.set(key, {
        id: key,
        name: r.productName,
        sku: r.sku,
        brand: "",
        category: r.category,
        sellPrice: r.sellPrice,
        variants: [],
      });
    }
    byProduct.get(key).variants.push({ id: r.id, color: r.color, size: r.size, barcode: r.barcode, sku: r.sku, price: r.sellPrice, stock: r.stock });
  }
  return [...byProduct.values()].map((p) => ({
    ...p,
    sku: p.variants[0]?.sku ?? p.sku,
    colors: [...new Set(p.variants.map((v) => v.color).filter(Boolean))],
    sizes: [...new Set(p.variants.map((v) => v.size).filter(Boolean))],
    variantsCount: p.variants.length,
    totalStock: p.variants.reduce((s, v) => s + v.stock, 0),
  }));
}

/** Clamp a typed quantity to a printable whole number. */
export const clampLabelQty = (value) => Math.max(0, Math.min(MAX_LABELS_PER_VARIANT, Math.floor(Number(value)) || 0));

/**
 * Label counts from the server barcode handoff for one purchase order
 * (GET /purchase-orders/{id}/barcode-labels via barcodeLabelsFromApi):
 * copies are the GOOD quantity received per variant — never ordered,
 * damaged or quarantined pieces, and partial receipts count. Rows whose
 * variant has no barcode are reported as missing, never given a count.
 */
export function countsFromBarcodeLabels(rows) {
  const counts = {};
  const missing = [];
  for (const row of rows ?? []) {
    if (row.needsBarcode || !row.barcode) {
      missing.push(row.variantId);
      continue;
    }
    counts[row.variantId] = clampLabelQty((counts[row.variantId] ?? 0) + Number(row.qty));
  }
  return { counts, missing, pieces: Object.values(counts).reduce((sum, n) => sum + n, 0) };
}

/**
 * The print queue: one row per variant with a count, carrying the
 * VARIANT's own price (a size priced differently must not print the
 * product's first price) and only variants that have a real barcode.
 */
export function labelRowsFromCounts(products, counts) {
  return (products ?? []).flatMap((p) =>
    p.variants
      .filter((v) => (counts[v.id] ?? 0) > 0 && v.barcode)
      .map((v) => ({
        id: v.id,
        productName: p.name,
        color: v.color,
        size: v.size,
        barcode: v.barcode,
        sku: v.sku,
        sellPrice: v.price,
        qty: counts[v.id] ?? 0,
      })),
  );
}
