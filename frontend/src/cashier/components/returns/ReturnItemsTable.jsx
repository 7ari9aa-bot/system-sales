import { Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import QtyStepper from "@/cashier/components/exchanges/QtyStepper";
import { CONDITIONS, conditionEffect, conditionLabel } from "@/cashier/api/returnPlan";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { fmtInt, fmtMoney, fmtMoneyOrDash } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";
import { RETURNS_VISIBLE_ROWS } from "./returnTableLayout";

// Under an 860px container (a 1024 till, or one half of the side-by-side layout from 1024px) the
// columns below switch to their narrow widths and headers may wrap at 10px instead of
// truncating — the table fits its container, it never scrolls sideways to reach a column.
const HCELL = "whitespace-nowrap border border-slate-700 bg-slate-800 px-0.5 py-1.5 text-[11px] text-slate-50 @max-[860px]:whitespace-normal @max-[860px]:py-0.5 @max-[860px]:text-[10px] @max-[860px]:leading-tight";
const CELL = "border border-border px-1.5 py-0.5 @max-[860px]:px-0.5";

// جدول أصناف المرتجع: القطع المنقولة من الفاتورة الأصلية مع تعديل الكمية أو حذف البند.
export default function ReturnItemsTable({ lines, totals, onQty, onQtyStep, onRemove, onCondition, readOnly = false, minRows = RETURNS_VISIBLE_ROWS }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  void minRows; // visible-row contract is fixed at RETURNS_VISIBLE_ROWS (10)
  const rows = Array.from({ length: Math.max(RETURNS_VISIBLE_ROWS, lines.length) }, (_, index) => lines[index] ?? null);

  return (
    <div className="flex min-w-0 min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border shadow-card border-border bg-card">
      <div className="flex h-10 shrink-0 flex-nowrap items-center justify-between gap-3 overflow-hidden border-b border-border bg-muted/40 px-2.5">
        <p className="font-heading text-[13px] font-bold">{t("cashier.returns.itemsTitle", "أصناف المرتجع")}</p>
        <p className="text-[11px] text-muted-foreground">
          {lines.length > 0 ? t("cashier.returns.movedPieces", { n: totals.pieces == null ? "—" : fmtInt(totals.pieces), _fallback: "القطع المنقولة من الفاتورة: {n}" }) : t("cashier.returns.moveHint", "انقل القطع من جدول الفاتورة بزر الإرجاع")}
        </p>
      </div>

      {/* The scroll viewport caps at 10 body rows (see returnTableLayout.js): extra rows scroll
          inside while the header and the totals footer stay pinned. Columns carry narrow
          container widths, so a narrow screen fits the whole table instead of scrolling it
          sideways or truncating headers. */}
      <div className={`@container min-h-0 flex-1 overflow-auto scroll-slim [scroll-padding-bottom:0.5rem] [scrollbar-gutter:stable] ${rows.length > RETURNS_VISIBLE_ROWS ? "pb-2" : ""}`}>
        <table className={`ret-table w-full table-fixed border-collapse text-[13px] ${rows.length <= RETURNS_VISIBLE_ROWS ? "h-full" : ""}`}>
          <colgroup>
            <col className="w-[36px] @min-[860px]:w-[46px]" />
            <col className="w-[68px] @min-[860px]:w-[120px]" />
            <col />
            <col className="w-[48px] @min-[860px]:w-[52px]" />
            <col className="w-[52px] @min-[860px]:w-[84px]" />
            <col className="w-[96px] @max-[560px]:w-[76px] @min-[860px]:w-[98px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
            {/* Delete: 36 narrow still fits the 24px button + 4px cell padding, and
                keeps the narrow total inside the 646px box with the name column >= 72px
                after the size column widened to 48. */}
            <col className="w-[36px] @min-[860px]:w-[44px]" />
          </colgroup>

          <thead className="sticky top-0 z-10">
            <tr className="h-8 font-bold">
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colIndex", "م")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colCode", "كود الصنف")}</th>
              <th className={cn(HCELL, "text-start")}>{t("cashier.returns.colProduct", "اسم المنتج")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colSize", "المقاس")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colColor", "اللون")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colQty", "الكمية")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colPrice", "السعر")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colCondition", "حالة القطعة")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colTotal", "الإجمالي")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colDelete", "حذف")}</th>
            </tr>
          </thead>

          <tbody>
            {rows.map((line, index) => {
              if (!line) {
                // Numbered filler slot: holds the table at 10 rows, "—" everywhere
                // else so it never reads as a real line.
                return (
                  <tr key={`empty-${index}`} data-filler-row="true" className={cn("h-8 text-muted-foreground/70", index % 2 === 1 ? "bg-muted/20" : "bg-card")}>
                    <td className={cn(CELL, "num text-center text-xs")}>{index + 1}</td>
                    {Array.from({ length: 9 }, (_, blank) => (
                      <td key={`blank-${blank}`} className={cn(CELL, "text-center")}>—</td>
                    ))}
                  </tr>
                );
              }

              return (
                <tr key={line.key} className={cn("h-8 transition-colors", index % 2 === 1 ? "bg-muted/20" : "bg-card", "hover:bg-accent/25")}>
                  <td className={cn(CELL, "num text-center text-xs text-muted-foreground")}>{index + 1}</td>
                  <td className={cn(CELL, "num break-all text-center text-[10px] leading-tight text-muted-foreground")} title={line.barcode}>{line.barcode}</td>
                  <td className={cn(CELL, "whitespace-normal break-words leading-tight font-medium")} title={line.name}>
                    {line.name}
                  </td>
                  <td className={cn(CELL, "text-center font-semibold")}>{line.size}</td>
                  <td className={cn(CELL, "overflow-hidden")}>
                    <ColorSwatch color={line.color} hex={line.hex} showLabel className="justify-center" />
                  </td>
                  <td className={CELL}>
                    <QtyStepper compact
                      value={line.returnQty}
                      max={line.maxQty}
                      label={line.name}
                      disabled={readOnly}
                      onChange={(value) => onQty(line.key, value)}
                      onStep={(delta) => onQtyStep(line.key, delta)}
                    />
                  </td>
                  <td className={cn(CELL, "num text-center")}>{fmtMoney(line.unitNet)}</td>
                  <td className={CELL}>
                    {line.returnQty > 0 ? (
                      <select
                        className="h-7 w-full rounded-md border border-border rounded-2xl border border-border bg-card shadow-card px-1 text-[11px]"
                        value={line.condition ?? "sellable"}
                        title={conditionEffect(line.condition, lang)}
                        aria-label={t("cashier.returns.conditionOf", { name: line.name, _fallback: "حالة القطعة {name}" })}
                        disabled={readOnly}
                        onChange={(e) => onCondition?.(line.key, e.target.value)}
                      >
                        {CONDITIONS.map((c) => (
                          <option key={c.value} value={c.value}>{conditionLabel(c.value, lang)}</option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-center text-[11px] text-muted-foreground">—</span>
                    )}
                  </td>
                  <td className={cn(CELL, "num text-center font-bold text-rose-600")}>{fmtMoney(line.unitNet * line.returnQty)}</td>
                  <td className={cn(CELL, "text-center")}>
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      className="h-6 w-6 border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive"
                      disabled={readOnly}
                      onClick={() => onRemove(line)}
                      aria-label={t("cashier.returns.deleteOf", { name: line.name, _fallback: "حذف {name}" })}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {/* Totals footer pinned OUTSIDE the scroll viewport: row 10 can never
          slide under it or clip against it, and no void opens between the
          last row and the footer when the card is taller than 10 rows
          (the h-full table distributes that height across the rows). */}
      <div className="@container shrink-0 pe-[6px]" data-testid="return-table-footer">
        <table className="ret-table w-full table-fixed border-collapse text-[13px]">
          <colgroup>
            <col className="w-[36px] @min-[860px]:w-[46px]" />
            <col className="w-[68px] @min-[860px]:w-[120px]" />
            <col />
            <col className="w-[48px] @min-[860px]:w-[52px]" />
            <col className="w-[52px] @min-[860px]:w-[84px]" />
            <col className="w-[96px] @max-[560px]:w-[76px] @min-[860px]:w-[98px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
                      {/* Delete: 36 narrow still fits the 24px button + 4px cell padding, and
                          keeps the narrow total inside the 646px box with the name column >= 72px
                          after the size column widened to 48. */}
            <col className="w-[36px] @min-[860px]:w-[44px]" />
          </colgroup>

          <tfoot>
            <tr className="h-8 font-bold">
              <td colSpan={5} className={cn(HCELL, "px-2.5 text-start")}>
                {t("cashier.returns.itemsTotal", "إجمالي الأصناف المرتجعة")}
              </td>
              <td className={cn(HCELL, "num whitespace-nowrap text-center")}>{totals.pieces == null ? "—" : fmtInt(totals.pieces)}</td>
              <td className={HCELL} />
              <td className={HCELL} />
              <td className={cn(HCELL, "num whitespace-nowrap text-center")}>{fmtMoneyOrDash(totals.value)}</td>
              <td className={HCELL} />
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}