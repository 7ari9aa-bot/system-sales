/**
 * مصفوفة تركيبات المنتج الأب: لون × مقاس (نموذج Lightspeed للملابس).
 *
 * The catalog list row aggregates a model (variant count, total pieces,
 * price range) and drops the per-variant axes, so the matrix is built
 * from the variants of GET /products/{id} — the same read the editor
 * opens with, stock extras included. No new endpoint, no new contract.
 *
 * Rules that keep the matrix honest:
 *  - axis spellings resolve through optionAxis3, the one reader every
 *    other surface uses ("اللون"/color/Colour, "المقاس"/size, plus the
 *    merchant-named third axis);
 *  - sizes read in shop order (XS S M L XL, then numbers) via sizeRank,
 *    never alphabetically; colours keep first-seen (shop) order;
 *  - a colour×size cell may hold several variants (third axis, or
 *    duplicate rows from an import): the cell sums their pieces and
 *    keeps every variant listed — nothing is silently collapsed;
 *  - a missing combination stays missing (null cell), it is not a
 *    zero-stock variant;
 *  - inactive variants stay visible and flagged, matching the list
 *    row's variant count, which counts them too.
 */
import { optionAxis3 } from "@/cashier/api/catalogAdapter";
import { sizeRank } from "@/cashier/lib/variantPicker";

const bySize = (a, b) => {
  const [ra, rb] = [sizeRank(a), sizeRank(b)];
  return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
};

function toCellVariant(variant) {
  const { color, size, third, thirdAxis } = optionAxis3(variant?.option_values);
  const price = Number(variant?.price);
  return {
    id: String(variant?.id ?? ""),
    sku: String(variant?.sku ?? "").trim(),
    colour: color,
    size,
    third,
    thirdAxis,
    stock: Number(variant?.stock) || 0,
    price: Number.isFinite(price) ? price : null,
    isActive: variant?.is_active !== false,
  };
}

/**
 * { sizes, rows: [{ colour, cells, stock }], variantCount, stock,
 *   thirdAxes } — cells align with sizes; a null cell is a combination
 * the model does not come in. Empty colour/size keys stay "" here;
 * the caller labels them ("بلا لون" / "مقاس واحد") in the UI language.
 */
export function buildVariantMatrix(variants = []) {
  const list = (Array.isArray(variants) ? variants : []).map(toCellVariant);
  const sizes = [...new Set(list.map((v) => v.size))].sort(bySize);
  const colours = [...new Set(list.map((v) => v.colour))];
  const thirdAxes = [...new Set(list.map((v) => v.thirdAxis).filter(Boolean))];

  const rows = colours.map((colour) => {
    const cells = sizes.map((size) => {
      const cellVariants = list.filter((v) => v.colour === colour && v.size === size);
      if (!cellVariants.length) return null;
      const prices = cellVariants.map((v) => v.price).filter((p) => p !== null);
      return {
        variants: cellVariants,
        stock: cellVariants.reduce((sum, v) => sum + v.stock, 0),
        priceFrom: prices.length ? Math.min(...prices) : null,
        priceTo: prices.length ? Math.max(...prices) : null,
        // Inactive only when every variant in the cell is inactive: one
        // live variant means the combination can still be sold.
        inactive: cellVariants.every((v) => !v.isActive),
      };
    });
    return {
      colour,
      cells,
      stock: cells.reduce((sum, cell) => sum + (cell?.stock ?? 0), 0),
    };
  });

  return {
    sizes,
    rows,
    variantCount: list.length,
    stock: list.reduce((sum, v) => sum + v.stock, 0),
    thirdAxes,
  };
}
