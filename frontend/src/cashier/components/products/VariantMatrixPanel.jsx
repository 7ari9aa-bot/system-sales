import { useMemo } from "react";
import { RotateCcw } from "lucide-react";
import { DsButton } from "@/components/ds";
import { useProductVariants } from "@/cashier/api/useProductMatrix";
import { currencySign, fmtInt, fmtNumber } from "@/cashier/lib/format";
import { buildVariantMatrix } from "./variantMatrix";

/**
 * The expanded parent product: colour rows × size columns, pieces on the
 * shelf in each cell (Lightspeed's apparel matrix, not a flat variant
 * list). Mounted only while its row is expanded, so the detail read
 * behind it runs for the one product the shopkeeper opened.
 *
 * Colour names are the shop's own words — there is no colour-hex in the
 * catalog data, so no swatch is invented for them; the name itself is
 * the row header. Stock 0 says «نفد» in words, never colour alone, and
 * a combination the model does not come in reads as missing, not zero.
 */
export default function VariantMatrixPanel({ row, t, id }) {
  const query = useProductVariants(row.id);
  const matrix = useMemo(() => buildVariantMatrix(query.data ?? []), [query.data]);

  const colourLabel = (colour) => colour || t("catalog.matrix.noColour", "بلا لون");
  const sizeLabel = (size) => size || t("catalog.matrix.oneSize", "مقاس واحد");
  const priceLabel = (cell) => {
    if (cell.priceFrom === null) return null;
    const range = cell.priceFrom === cell.priceTo
      ? fmtNumber(cell.priceFrom, 2)
      : `${fmtNumber(cell.priceFrom, 2)} – ${fmtNumber(cell.priceTo, 2)}`;
    return `${range} ${currencySign()}`;
  };

  if (query.isLoading) {
    return (
      <div id={id} role="status" aria-label={t("catalog.matrix.loading", "جارٍ تحميل التركيبات…")} className="grid gap-2 p-4">
        {[64, 48, 56].map((w) => (
          <div key={w} aria-hidden="true" className="ds-skeleton h-4" style={{ width: `${w}%` }} />
        ))}
      </div>
    );
  }

  if (query.isError) {
    return (
      <div id={id} role="alert" className="flex flex-wrap items-center gap-3 p-4">
        <div className="min-w-0">
          <p className="text-[14px] font-semibold text-[var(--ds-ink)]">
            {t("catalog.matrix.error", "تعذّر تحميل التركيبات")}
          </p>
          <p className="text-[13px] text-[var(--ds-ink-muted)]">
            {t("catalog.matrix.errorBody", "المنتج وتركيباته موجودة، لكن التحميل توقف. تأكد من الاتصال وحاول مرة أخرى.")}
          </p>
        </div>
        <DsButton variant="secondary" onClick={() => query.refetch()}>
          <RotateCcw className="h-4 w-4" aria-hidden="true" /> {t("catalog.retry", "حاول مرة أخرى")}
        </DsButton>
      </div>
    );
  }

  if (matrix.variantCount === 0) {
    return (
      <div id={id} className="p-4">
        <p className="text-[14px] font-semibold text-[var(--ds-ink)]">
          {t("catalog.matrix.empty", "لا تركيبات لهذا المنتج بعد")}
        </p>
        <p className="mt-1 text-[13px] text-[var(--ds-ink-muted)]">
          {t("catalog.matrix.emptyBody", "أضف المقاسات والألوان من «تعديل» المنتج، وستظهر هنا مصفوفة بالمقاس واللون.")}
        </p>
      </div>
    );
  }

  const columnTotals = matrix.sizes.map((_, i) =>
    matrix.rows.reduce((sum, r) => sum + (r.cells[i]?.stock ?? 0), 0),
  );

  return (
    <div id={id} className="max-w-full overflow-x-auto p-4">
      {row.matchedOnly && (
        <p className="pb-2 text-[12px] font-semibold text-[var(--ds-warning)]">
          {t("catalog.matrix.allVariantsNote", "المصفوفة تعرض كل تركيبات المنتج، لا المطابقة للبحث فقط")}
        </p>
      )}
      <table className="min-w-full border-collapse text-[13px] text-[var(--ds-ink)]">
        <caption className="pb-2 text-start text-[13px] font-semibold">
          {t("catalog.matrix.caption", {
            title: row.title || t("catalog.productFallback", "المنتج"),
            variants: fmtInt(matrix.variantCount),
            pieces: fmtInt(matrix.stock),
            _fallback: "تركيبات «{title}» بالمقاس واللون — {variants} تركيبة · {pieces} قطعة",
          })}
        </caption>
        <thead>
          <tr className="border-b border-[var(--ds-line)] bg-[var(--ds-table-head-bg)]">
            <th scope="col" className="h-8 px-2.5 py-0 text-start text-[12px] font-semibold text-[var(--ds-table-head-ink)]">
              {t("catalog.matrix.colour", "اللون")}
            </th>
            {matrix.sizes.map((size) => (
              <th key={size || "one-size"} scope="col" className="h-8 min-w-[76px] px-2.5 py-0 text-center text-[12px] font-semibold text-[var(--ds-table-head-ink)]">
                <bdi>{sizeLabel(size)}</bdi>
              </th>
            ))}
            <th scope="col" className="h-8 px-2.5 py-0 text-center text-[12px] font-semibold text-[var(--ds-table-head-ink)]">
              {t("catalog.matrix.total", "الإجمالي")}
            </th>
          </tr>
        </thead>
        <tbody>
          {matrix.rows.map((matrixRow) => (
            <tr key={matrixRow.colour || "no-colour"} className="border-b border-[var(--ds-line)]">
              <th scope="row" className="px-2.5 py-1.5 text-start font-semibold">
                <bdi>{colourLabel(matrixRow.colour)}</bdi>
              </th>
              {matrixRow.cells.map((cell, i) => (
                <td
                  key={matrix.sizes[i] || "one-size"}
                  className="px-2.5 py-1.5 text-center align-middle tabular-nums"
                  title={cell ? cell.variants.map((v) => v.sku).filter(Boolean).join("، ") || undefined : undefined}
                >
                  {cell === null ? (
                    <>
                      <span aria-hidden="true" className="text-[var(--ds-ink-muted)]">—</span>
                      <span className="sr-only">
                        {t("catalog.matrix.missing", {
                          colour: colourLabel(matrixRow.colour),
                          size: sizeLabel(matrix.sizes[i]),
                          _fallback: "لا توجد تركيبة {colour} مقاس {size}",
                        })}
                      </span>
                    </>
                  ) : (
                    <span className={cell.inactive ? "opacity-60" : undefined}>
                      <span className="block font-bold">
                        {fmtInt(cell.stock)}
                        <span className="sr-only">
                          {" "}
                          {t("catalog.matrix.cellPieces", {
                            colour: colourLabel(matrixRow.colour),
                            size: sizeLabel(matrix.sizes[i]),
                            _fallback: "قطعة — {colour} مقاس {size}",
                          })}
                        </span>
                      </span>
                      {cell.stock === 0 && (
                        <span className="mt-0.5 inline-block rounded-full bg-[var(--ds-warning-soft)] px-2 py-px text-[12px] font-semibold text-[var(--ds-warning)]">
                          {t("catalog.matrix.outOfStock", "نفد")}
                        </span>
                      )}
                      {priceLabel(cell) && (
                        <span className="block text-[12px] text-[var(--ds-ink-muted)]">
                          <bdi>{priceLabel(cell)}</bdi>
                        </span>
                      )}
                      {cell.variants.length > 1 && (
                        <span className="block text-[12px] text-[var(--ds-ink-muted)]">
                          {cell.variants
                            .map((v) => [v.third || v.sku, fmtInt(v.stock)].filter(Boolean).join(": "))
                            .join(" · ")}
                        </span>
                      )}
                      {cell.inactive && (
                        <span className="block text-[12px] font-semibold text-[var(--ds-ink-muted)]">
                          {t("catalog.matrix.inactive", "غير مفعّلة")}
                        </span>
                      )}
                    </span>
                  )}
                </td>
              ))}
              <td className="px-2.5 py-1.5 text-center font-bold tabular-nums">{fmtInt(matrixRow.stock)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="bg-[var(--ds-surface-subtle)] font-bold">
            <th scope="row" className="px-2.5 py-1.5 text-start">
              {t("catalog.matrix.total", "الإجمالي")}
            </th>
            {columnTotals.map((total, i) => (
              <td key={matrix.sizes[i] || "one-size"} className="px-2.5 py-1.5 text-center tabular-nums">
                {fmtInt(total)}
              </td>
            ))}
            <td className="px-2.5 py-1.5 text-center tabular-nums">{fmtInt(matrix.stock)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
