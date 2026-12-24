import { RotateCcw, X } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import QtyStepper from "@/cashier/components/exchanges/QtyStepper";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { fmtInt, fmtMoney, fmtMoneyOrDash } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";
import { lineRestock } from "@/cashier/api/returnPlan";
import { useOptionalT } from "@/lib/i18n";
import { RETURNS_VISIBLE_ROWS } from "./returnTableLayout";

// Under an 860px container (a 1024 till, or one half of the side-by-side layout from 1024px) the
// columns below switch to their narrow widths and headers may wrap at 10px instead of
// truncating — the table fits its container, it never scrolls sideways to reach a column.
const HCELL = "whitespace-nowrap border border-slate-700 bg-slate-800 px-0.5 py-1.5 text-[11px] text-slate-50 @max-[860px]:whitespace-normal @max-[860px]:py-0.5 @max-[860px]:text-[10px] @max-[860px]:leading-tight";
const CELL = "border border-border px-1.5 py-0.5 @max-[860px]:px-0.5";

// جدول الفاتورة الأصلية: المباع وما سبق استرجاعه والمتاح، مع عمود «إرجاع» لنقل القطعة إلى جدول المرتجع.
export default function ReturnOriginalTable({ invoice, lines, onStart, onQty, onQtyStep, onCancel, onRestock, wholeRestock = true, totals, readOnly = false, minRows = RETURNS_VISIBLE_ROWS }) {
  const t = useOptionalT();
  void minRows; // visible-row contract is fixed at RETURNS_VISIBLE_ROWS (10)
  const rows = Array.from({ length: Math.max(RETURNS_VISIBLE_ROWS, lines.length) }, (_, index) => lines[index] ?? null);
  const pickedCount = lines.filter((l) => l.returnQty > 0).length;

  return (
    <div className="flex min-w-0 min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border shadow-card border-border bg-card">
      <div className="flex h-10 shrink-0 flex-nowrap items-center justify-between gap-3 overflow-hidden border-b border-border bg-muted/40 px-2.5">
        <p className="font-heading text-[13px] font-bold">
          {t("cashier.returns.originalInvoice", "الفاتورة الأصلية")}
          {invoice ? <span className="num ms-1.5 text-muted-foreground">{invoice.number}</span> : null}
        </p>
        <p className="text-[11px] text-muted-foreground">
          {invoice
            ? t("cashier.returns.pickHint", { n: fmtInt(pickedCount), _fallback: "اضغط زر الإرجاع لنقل القطعة إلى جدول المرتجع ({n} بند)" })
            : t("cashier.returns.searchFirstHint", "ابحث عن الفاتورة الأصلية بالأعلى لعرض أصنافها")}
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
            <col className="w-[52px] @min-[860px]:w-[56px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
            <col className="w-[96px] @max-[560px]:w-[86px] @min-[860px]:w-[100px]" />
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
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colTotal", "الإجمالي")}</th>
              <th className={cn(HCELL, "text-center")}>{t("cashier.returns.colReturn", "إرجاع")}</th>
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
                    {Array.from({ length: 8 }, (_, blank) => (
                      <td key={`blank-${blank}`} className={cn(CELL, "text-center")}>—</td>
                    ))}
                  </tr>
                );
              }

              const fullyPicked = line.returnQty > 0 && line.returnQty >= line.maxQty;

              return (
                <tr
                  key={line.key}
                  className={cn(
                    "h-8 transition-colors",
                    fullyPicked
                      ? "bg-muted/40 text-muted-foreground"
                      : line.returnQty > 0
                        ? "bg-accent/50"
                        : index % 2 === 1
                          ? "bg-muted/20"
                          : "bg-card",
                  )}
                >
                  <td className={cn(CELL, "num text-center text-xs text-muted-foreground")}>{index + 1}</td>
                  <td className={cn(CELL, "num break-all text-center text-[10px] leading-tight text-muted-foreground")} title={line.barcode}>
                    {line.barcode}
                  </td>
                  <td className={cn(CELL, "whitespace-normal break-words leading-tight font-medium")} title={line.name}>
                    {line.name}
                  </td>
                  <td className={cn(CELL, "text-center font-semibold")}>{line.size}</td>
                  <td className={cn(CELL, "truncate")} title={line.color}>
                    <ColorSwatch color={line.color} hex={line.hex} showLabel className="justify-center" />
                  </td>
                  <td className={cn(CELL, "num text-center")}>
                    {fmtInt(line.qty)}
                    {line.alreadyReturned > 0 && (
                      <span className="block text-[10px] text-rose-600" title={t("cashier.returns.availableTitle", "المتاح للاسترجاع بعد ما سبق")}>
                        {t("cashier.returns.available", { n: fmtInt(line.maxQty), _fallback: "متاح {n}" })}
                      </span>
                    )}
                  </td>
                  <td className={cn(CELL, "num whitespace-nowrap text-center text-[12px]")}>{fmtMoney(line.unitNet)}</td>
                  <td className={cn(CELL, "num whitespace-nowrap text-center text-[12px] font-bold")}>{fmtMoney(line.total)}</td>
                  <td className={cn(CELL, "text-center")}>
                    {line.maxQty === 0 ? (
                      <span className="text-[10px] font-semibold text-muted-foreground">{t("cashier.returns.alreadyReturned", "سبق استرجاعه")}</span>
                    ) : line.returnQty === 0 ? (
                      <div className="flex items-center justify-center gap-1">
                        <Button
                          type="button"
                          variant="outline"
                          size="icon"
                          className="h-6 w-6 border-primary/40 text-primary hover:bg-accent hover:text-accent-foreground"
                          disabled={readOnly}
                          onClick={() => onStart(line.key)}
                          aria-label={t("cashier.returns.returnOf", { name: line.name, _fallback: "إرجاع {name}" })}
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                        </Button>
                        <span className="num text-[10px] text-muted-foreground">{t("cashier.returns.available", { n: fmtInt(line.maxQty), _fallback: "متاح {n}" })}</span>
                      </div>
                    ) : (
                      <div className="flex flex-col items-center gap-0.5">
                        <div className="flex flex-wrap items-center justify-center gap-1">
                          <QtyStepper compact
                            value={line.returnQty}
                            max={line.maxQty}
                            label={line.name}
                            disabled={readOnly}
                            onChange={(value) => onQty(line.key, value)}
                            onStep={(delta) => onQtyStep(line.key, delta)}
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-5 w-5 text-muted-foreground hover:text-destructive"
                            disabled={readOnly}
                            onClick={() => onCancel(line.key)}
                            aria-label={t("cashier.returns.cancelReturnOf", { name: line.name, _fallback: "إلغاء إرجاع {name}" })}
                          >
                            <X className="h-3 w-3" />
                          </Button>
                        </div>
                      <div className="flex flex-wrap items-center justify-center gap-x-1">
                        <span className="num whitespace-nowrap text-[10px] font-semibold text-rose-600">{fmtMoney(line.unitNet * line.returnQty)}</span>
                        {onRestock && (
                          // Each piece's own shelf decision: a jacket back on the rail, a torn shirt not.
                          // On the same line as the amount, so a picked row stays close to one row tall.
                          <label className="flex cursor-pointer items-center gap-0.5 whitespace-nowrap text-[10px] font-semibold text-foreground/80">
                            <input
                              type="checkbox"
                              checked={lineRestock(line, wholeRestock)}
                              disabled={readOnly}
                              onChange={(e) => onRestock(line.key, e.target.checked)}
                              aria-label={t("cashier.returns.restockOf", { name: line.name, _fallback: "إرجاع {name} للرف" })}
                              className="h-3 w-3 accent-[#F97316]"
                            />
                            {t("cashier.returns.toShelf", "للرف")}
                          </label>
                        )}
                      </div>
                      </div>
                    )}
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
            <col className="w-[52px] @min-[860px]:w-[56px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
            <col className="w-[96px] @max-[560px]:w-[86px] @min-[860px]:w-[100px]" />
          </colgroup>

          <tfoot>
            <tr className="h-8 font-bold">
              <td colSpan={5} className={cn(HCELL, "px-2.5 text-start")}>
                {t("cashier.returns.totalValue", "إجمالي قيمة المرتجع")}
              </td>
              <td className={cn(HCELL, "num whitespace-nowrap text-center")}>{totals.pieces == null ? "—" : fmtInt(totals.pieces)}</td>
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