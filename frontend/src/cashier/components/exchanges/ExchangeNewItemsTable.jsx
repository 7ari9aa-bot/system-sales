import { Trash2, TriangleAlert } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import QtyStepper from "@/cashier/components/exchanges/QtyStepper";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { fmtInt, fmtMoney } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";
import { RETURNS_VISIBLE_ROWS } from "@/cashier/components/returns/returnTableLayout";

// Under an 860px container (a 1024 till, or one half of the side-by-side layout from 1024px) the
// columns below switch to their narrow widths and headers may wrap at 10px instead of
// truncating — the table fits its container, it never scrolls sideways to reach a column.
const HCELL = "whitespace-nowrap border border-slate-700 bg-slate-800 px-0.5 py-1.5 text-[11px] text-slate-50 @max-[860px]:whitespace-normal @max-[860px]:py-0.5 @max-[860px]:text-[10px] @max-[860px]:leading-tight";
const CELL = "border border-border px-1.5 py-0.5 @max-[860px]:px-0.5";
const MIN_ROWS = RETURNS_VISIBLE_ROWS; // same contract as returns: exactly 10 numbered rows visible, scroll beyond

// جدول المنتجات البديلة: خانة المسح/البحث داخل الصف الأخير، مع نتائج مطابقة أسفل الجدول.
export default function ExchangeNewItemsTable({
  lines,
  term,
  onTermChange,
  onSubmit,
  onQty,
  onQtyStep,
  onRemove,
  matches,
  onPick,
  error,
  totals,
  readOnly = false,
  movedPieces = 0,
  swapSiblings = [],
  minRows = MIN_ROWS,
}) {
  void minRows; // visible-row contract is fixed at MIN_ROWS (10)
  const rows = Array.from({ length: Math.max(MIN_ROWS, lines.length + 1) }, (_, index) => lines[index] ?? null);
  const showMatches = term.trim().length > 0 && matches.length > 0;

  return (
    <div className="relative flex min-w-0 min-h-0 flex-1 flex-col overflow-visible rounded-2xl border shadow-card border-border bg-card">
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl">
      <div className="flex h-10 shrink-0 flex-nowrap items-center justify-between gap-3 overflow-hidden border-b border-border bg-muted/40 px-2.5">
        <p className="font-heading text-[13px] font-bold">القطع البديلة</p>
        <p className="text-[11px] text-muted-foreground">
          {movedPieces > 0 ? `القطع المُحوَّلة من الفاتورة: ${fmtInt(movedPieces)}` : "امسح باركود القطعة الجديدة أو ابحث بالاسم أو اللون"}
        </p>
      </div>

      {swapSiblings.length ? (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-border bg-accent/30 px-2.5 py-1.5" data-testid="quick-swap">
          <span className="text-[11px] font-semibold text-muted-foreground">تبديل سريع لنفس الموديل:</span>
          {swapSiblings.map((v) => (
            <button key={v.id} type="button" disabled={readOnly} onClick={() => onPick(v)}
              className="num rounded-full border border-border bg-card px-2 py-0.5 text-[11px] font-semibold hover:border-primary hover:text-primary">
              {v.size}{v.color ? ` · ${v.color}` : ""} — متاح {fmtInt(v.stock)}
            </button>
          ))}
        </div>
      ) : null}
      <div className={`@container min-h-0 flex-1 overflow-auto scroll-slim [scroll-padding-bottom:0.5rem] [scrollbar-gutter:stable] ${rows.length > MIN_ROWS ? "pb-2" : ""}`}>
        <table className={`ret-table w-full table-fixed border-collapse text-[13px] ${rows.length <= MIN_ROWS ? "h-full" : ""}`}>
          <colgroup>
            <col className="w-[36px] @min-[860px]:w-[46px]" />
            <col className="w-[68px] @min-[860px]:w-[120px]" />
            <col />
            <col className="w-[48px] @min-[860px]:w-[52px]" />
            <col className="w-[52px] @min-[860px]:w-[84px]" />
            <col className="w-[96px] @max-[560px]:w-[76px] @min-[860px]:w-[108px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
            <col className="w-[44px] @min-[860px]:w-[52px]" />
          </colgroup>

          <thead className="sticky top-0 z-10">
            <tr className="h-8 font-bold">
              <th className={cn(HCELL, "text-center")}>م</th>
              <th className={cn(HCELL, "text-center")}>الباركود</th>
              <th className={cn(HCELL, "text-start")}>اسم المنتج</th>
              <th className={cn(HCELL, "text-center")}>المقاس</th>
              <th className={cn(HCELL, "text-center")}>اللون</th>
              <th className={cn(HCELL, "text-center")}>الكمية</th>
              <th className={cn(HCELL, "text-center")}>السعر</th>
              <th className={cn(HCELL, "text-center")}>الإجمالي</th>
              <th className={cn(HCELL, "text-center")}>حذف</th>
            </tr>
          </thead>

          <tbody>
            {rows.map((line, index) => {
              if (!line) {
                const isEntryRow = index === lines.length;
                return (
                  <tr key={`empty-${index}`} data-filler-row="true" className={cn("h-8", index % 2 === 1 ? "bg-muted/20" : "bg-card")}>
                    <td className={cn(CELL, "num text-center text-xs text-muted-foreground/70")}>{index + 1}</td>
                    <td className={cn(CELL, "p-0.5")} colSpan={isEntryRow ? 3 : 1}>
                      {isEntryRow ? (
                        <input
                          value={term}
                          onChange={(e) => onTermChange(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              onSubmit();
                            }
                          }}
                          placeholder="الاسم أو اللون أو الباركود"
                          autoComplete="off"
                          disabled={readOnly}
                          className="num h-6 w-full rounded-md border border-input bg-background px-2 text-start text-[12px] font-semibold outline-none focus:ring-1 focus:ring-ring disabled:opacity-50"
                          aria-label="بحث عن المنتج البديل"
                        />
                      ) : null}
                    </td>
                    {Array.from({ length: isEntryRow ? 5 : 7 }, (_, blank) => (
                      <td key={`blank-${blank}`} className={cn(CELL, "text-center text-muted-foreground/70")}>—</td>
                    ))}
                  </tr>
                );
              }

              return (
                <tr key={line.lineId} className={cn("h-8 transition-colors", index % 2 === 1 ? "bg-muted/20" : "bg-card", "hover:bg-accent/25")}>
                  <td className={cn(CELL, "num text-center text-xs text-muted-foreground")}>{index + 1}</td>
                  <td className={cn(CELL, "num break-all text-center text-[10px] leading-tight text-muted-foreground")} title={line.barcode}>{line.barcode}</td>
                  <td className={cn(CELL, "whitespace-normal break-words leading-tight font-medium")} title={line.name}>
                    {line.name}
                  </td>
                  <td className={cn(CELL, "text-center font-semibold")}>{line.size}</td>
                  <td className={cn(CELL, "truncate")} title={line.color}>
                    <ColorSwatch color={line.color} hex={line.hex} showLabel className="justify-center" />
                  </td>
                  <td className={CELL}>
                    <QtyStepper compact
                      value={line.qty}
                      max={Math.max(line.stock, line.qty)}
                      label={line.name}
                      disabled={readOnly}
                      onChange={(value) => onQty(line.lineId, value)}
                      onStep={(delta) => onQtyStep(line.lineId, delta)}
                    />
                  </td>
                  <td className={cn(CELL, "num whitespace-nowrap text-center text-[12px]")}>{fmtMoney(line.price)}</td>
                  <td className={cn(CELL, "num whitespace-nowrap text-center text-[12px] font-bold")}>{fmtMoney(line.price * line.qty)}</td>
                  <td className={cn(CELL, "text-center")}>
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      className="h-6 w-6 border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive"
                      disabled={readOnly}
                      onClick={() => onRemove(line)}
                      aria-label={`حذف ${line.name}`}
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
            <col className="w-[96px] @max-[560px]:w-[76px] @min-[860px]:w-[108px]" />
            <col className="w-[64px] @min-[860px]:w-[92px]" />
            <col className="w-[108px] @max-[560px]:w-[78px] @min-[860px]:w-[118px]" />
            <col className="w-[44px] @min-[860px]:w-[52px]" />
          </colgroup>

          <tfoot>
            <tr className="h-8 font-bold">
              <td colSpan={5} className={cn(HCELL, "px-2.5 text-start")}>
                إجمالي قيمة البدائل
              </td>
              <td className={cn(HCELL, "num whitespace-nowrap text-center")}>{fmtInt(totals.pieces)}</td>
              <td className={HCELL} />
              <td className={cn(HCELL, "num whitespace-nowrap text-center")}>{fmtMoney(totals.value)}</td>
              <td className={HCELL} />
            </tr>
          </tfoot>
        </table>
      </div>

      </div>
      {(showMatches || error) && (
        <div className="absolute inset-x-0 top-full z-20 mt-1 rounded-2xl border border-border bg-card px-2 py-1.5 shadow-card">
          {error && (
            <p className="mb-1 flex items-center gap-3 text-[11px] font-semibold text-rose-600">
              <TriangleAlert className="h-3.5 w-3.5" />
              {error}
            </p>
          )}
          {showMatches && (
            <ul className="grid max-h-24 gap-1 overflow-y-auto scroll-slim sm:grid-cols-2">
              {matches.slice(0, 6).map((v) => (
                <li key={v.id}>
                  <button
                    type="button"
                    disabled={readOnly}
                    onClick={() => onPick(v)}
                    className="flex w-full items-center justify-between gap-3 rounded-md border border-border px-2 py-1 text-start transition-colors hover:border-primary hover:bg-accent"
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-[12px] font-medium">{v.productName}</span>
                      <span className="num block text-[10px] text-muted-foreground">
                        {v.color} / {v.size} • متاح {v.stock}
                      </span>
                    </span>
                    <span className="num shrink-0 text-[11px] font-semibold text-primary">{fmtMoney(v.sellPrice)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}