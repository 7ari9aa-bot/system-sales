import { useEffect, useRef, useState } from "react";
import { Minus, Plus, Trash2, TriangleAlert } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { committedQty, shownQty, typedQty } from "@/cashier/api/qtyDraft";
import { fmtInt, fmtMoney, fmtNumber } from "@/cashier/lib/format";
import { cn } from "@/cashier/lib/utils";

// Density contract: exactly 10 numbered rows visible by default (entry row +
// numbered filler slots with "—"), internal scroll beyond 10 lines.
const MIN_ROWS = 10;
const ROW_HEIGHT_PX = 34;
const SCROLL_MAX_HEIGHT_PX = 32 + MIN_ROWS * ROW_HEIGHT_PX + 32; // header + rows + totals
// رأس الجدول وصف الإجماليات: نفس الخلفية الداكنة ونفس ارتفاعات التصميم.
// Under an 860px container (a 1024 till) columns switch to narrow widths and headers wrap
// at 10px: the whole table fits with a readable name column, never a sideways scroll.
const HCELL = "border border-slate-700 bg-slate-800 px-2 py-1.5 text-[12px] text-slate-50 @max-[860px]:px-0.5 @max-[860px]:py-0.5 @max-[860px]:text-[10px] @max-[860px]:leading-tight";
const CELL = "border border-border px-2 py-0.5 @max-[860px]:px-0.5";
// إخفاء أسهم حقول الأرقام: الخانات مخصصة لرقم صغير فقط.
const NO_SPINNER = "[appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none";
// أزرار الكمية: هادئة حتى لا تنافس خانة الكتابة المباشرة.
const QTY_BTN = "h-8 w-8 shrink-0 @max-[860px]:h-7 @max-[860px]:w-7 text-muted-foreground hover:bg-accent hover:text-primary";

// خانة الكمية: الكتابة المباشرة هي الأساس، والأزرار مساعدة سريعة.
function QtyCell({ line, onQty, onQtyStep, onActivate, overStock }) {
  // What the cashier is typing. null = not typing, show the line's real quantity. The clamp (at least 1,
  // at most the stock) is applied once, on leaving the box or Enter, never per keystroke.
  const [draft, setDraft] = useState(null);
  const commit = () => {
    if (draft === null) return;
    onQty(line.lineId, committedQty(draft, line.qty, line.stock));
    setDraft(null);
  };
  return (
    <div className="flex items-center justify-center gap-0.5">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className={QTY_BTN}
        onClick={() => onQtyStep(line.lineId, -1)}
        aria-label={`تقليل كمية ${line.name}`}
      >
        <Minus className="h-3 w-3" />
      </Button>
      <input
        type="text"
        inputMode="numeric"
        pattern="[0-9]*"
        autoComplete="off"
        value={shownQty(draft, line.qty)}
        onFocus={(e) => {
          onActivate(line.lineId);
          e.target.select();
        }}
        onChange={(e) => setDraft(typedQty(e.target.value))}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          }
        }}
        className={cn(
          "num h-8 w-11 @max-[860px]:h-7 @max-[860px]:w-7 rounded-none border border-input bg-background text-center text-[14px] font-bold outline-none focus:border-ring focus:ring-1 focus:ring-ring",
          NO_SPINNER,
        )}
        aria-label={`كمية ${line.name}`}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className={QTY_BTN}
        onClick={() => onQtyStep(line.lineId, 1)}
        aria-label={`زيادة كمية ${line.name}`}
      >
        <Plus className="h-3 w-3" />
      </Button>
      {overStock && <TriangleAlert className="h-3.5 w-3.5 shrink-0 text-amber-600" aria-label="الكمية أكبر من المتاح" />}
    </div>
  );
}

// جدول أصناف الفاتورة بمقاسات التصميم (رأس داكن، صفوف متبادلة، صف إجماليات في نهاية الجدول)
// 10 صفوف مرقّمة على الأقل، وتمرير داخلي بعدها.
export default function PosInvoiceTable({
  lines,
  totals,
  activeLineId,
  onActivate,
  onQty,
  onQtyStep,
  onDiscount,
  onRemove,
  maxDiscount = 100,
  barcode = "",
  onBarcodeChange,
  onBarcodeSubmit,
  children,
}) {
  const scrollRef = useRef(null);
  const entryRef = useRef(null);
  const rowCount = Math.max(MIN_ROWS, lines.length + 1);
  const rows = Array.from({ length: rowCount }, (_, index) => lines[index] ?? null);
  const discountTotal = (totals?.linesDiscount ?? 0) + (totals?.invoiceDiscount ?? 0);

  // أي صنف جديد = نزول تلقائي لآخر صف.
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines.length]);

  // خانة الباركود ترجع لها التركيز تلقائياً بعد إضافة أو حذف صنف.
  useEffect(() => {
    entryRef.current?.focus();
  }, [lines.length]);

  return (
    <div className="min-h-0 flex-1">
      <div className="overflow-hidden rounded-none border border-border bg-card">
        {/* شريط عنوان الجدول: نفس تنسيق جدول الاستبدال (عنوان + ملخص مختصر) */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/40 px-2.5 py-1.5">
          <p className="font-heading text-[13px] font-bold">أصناف الفاتورة</p>
          <p className="num text-[11px] text-muted-foreground">
            {lines.length === 0
              ? "امسح الباركود أو اكتبه في خانة الباركود لإضافة أول صنف"
              : `${fmtInt(lines.length)} صنف • ${fmtInt(totals?.pieces ?? 0)} قطعة`}
          </p>
        </div>

        <div ref={scrollRef} className="@container overflow-auto scroll-slim" style={{ maxHeight: SCROLL_MAX_HEIGHT_PX }}>
        {/* 656px: a 1024 till minus sidebar (248) and the voice gutter (96) leaves ~658px;
            a wider floor pushed the total column off-screen into a sideways scroll. */}
        <table className="w-full min-w-[656px] table-fixed border-collapse text-[13px]">
          <colgroup>
            {/* الرقم والإجمالي بعرض ثابت حتى لا يُقصّا أبدًا — حتى بخط احتياطي أعرض قبل وصول خط الويب
                (قيس على DejaVu: خلية الرقم 45px والإجمالي 115px)؛ اسم المنتج يأخذ المساحة المتبقية */}
            <col className="w-[36px] @min-[860px]:w-[48px]" />
            {/* الباركود بعرض ثابت يتسع لـ 13 رقمًا (EAN-13) بخط 14px بلا قص؛ النسبة المئوية كانت تقصه تحت 1366 */}
            <col className="w-[124px] @min-[860px]:w-[128px]" />
            <col />
            {/* المقاس: 6% at a 1280 till is 54px — narrower than its own 12px header, so it
                clipped whenever the runner's Arabic font ran a pixel wider. Floor it. */}
            <col className="w-[46px] @min-[860px]:w-[max(6%,64px)]" />
            <col className="w-[46px] @min-[860px]:w-[9%]" />
            <col className="w-[88px] @min-[860px]:w-[11%]" />
            <col className="w-[56px] @min-[860px]:w-[8%]" />
            <col className="w-[46px] @min-[860px]:w-[8%]" />
            <col className="w-[104px] @min-[860px]:w-[120px]" />
            {/* حذف at 44px left its 12px header 2px of slack — clipped on wider fallback fonts */}
            <col className="w-[34px] @min-[860px]:w-[56px]" />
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
              <th className={cn(HCELL, "text-center")}>خصم %</th>
              <th className={cn(HCELL, "text-center")}>الإجمالي</th>
              <th className={cn(HCELL, "text-center")}>حذف</th>
            </tr>
          </thead>

          <tbody>
            {rows.map((line, index) => {
              if (!line) {
                // صف الإدخال: أول صف فاضي بعد آخر صنف يحمل خانة كتابة الباركود يدوياً أو بالمسح.
                const isEntryRow = index === lines.length;
                return (
                  <tr key={`empty-${index}`} data-filler-row="true" className={cn("h-[34px]", index % 2 === 1 ? "bg-muted/20" : "bg-card")}>
                    <td className={cn(CELL, "num text-center text-xs text-muted-foreground/70")}>{index + 1}</td>
                    <td className={cn(CELL, "p-0.5")}>
                      {isEntryRow ? (
                        <input
                          ref={entryRef}
                          value={barcode}
                          onChange={(e) => onBarcodeChange(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              onBarcodeSubmit();
                            }
                          }}
                          placeholder="امسح أو اكتب الباركود"
                          autoComplete="off"
                          autoCorrect="off"
                          autoCapitalize="off"
                          spellCheck={false}
                          className="num h-[30px] w-full rounded-none border border-input bg-background px-1 text-center text-[14px] font-semibold outline-none focus:ring-1 focus:ring-ring"
                          aria-label="باركود المنتج"
                        />
                      ) : (
                        <span className="block text-center text-muted-foreground/70">—</span>
                      )}
                    </td>
                    <td className={cn(CELL, "truncate p-0.5 text-xs text-muted-foreground/70")}>
                      {isEntryRow ? (
                        // A touch screen has no Enter key: a visible add button runs the same submit.
                        <button
                          type="button"
                          onClick={() => onBarcodeSubmit()}
                          disabled={!String(barcode ?? "").trim()}
                          className="h-[30px] rounded-none bg-primary px-4 text-[13px] font-bold !text-white shadow-sm transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          إضافة
                        </button>
                      ) : (
                        <span className="block text-center">—</span>
                      )}
                    </td>
                    {Array.from({ length: 7 }, (_, blank) => (
                      <td key={`blank-${blank}`} className={cn(CELL, "text-center text-muted-foreground/70")}>—</td>
                    ))}
                  </tr>
                );
              }

              const overStock = line.qty > line.stock;
              const active = line.lineId === activeLineId;
              const lineTotal = line.price * line.qty - line.discount;

              return (
                <tr
                  key={line.lineId}
                  onClick={() => onActivate(line.lineId)}
                  className={cn(
                    "h-[34px] transition-colors",
                    overStock ? "bg-amber-50" : active ? "bg-accent/70" : index % 2 === 1 ? "bg-muted/20" : "bg-card",
                    !overStock && !active && "hover:bg-accent/25",
                  )}
                >
                  {/* الصف المحدد: علامة جانبية بلون التمييز + رقم الصف مميز */}
                  <td
                    className={cn(
                      CELL,
                      "num text-center text-xs",
                      active ? "border-s-2 border-s-primary bg-primary/5 font-bold text-primary" : "text-muted-foreground",
                    )}
                  >
                    {index + 1}
                  </td>
                  <td className={cn(CELL, "num truncate text-center text-[12px] text-muted-foreground")} title={line.barcode || line.code}>
                    {line.barcode || line.code}
                  </td>
                  <td className={cn(CELL, "truncate", active ? "font-semibold text-foreground" : "font-medium")} title={line.name}>
                    <div>{line.name}</div>
                    {line.serialCodes?.length ? (
                      <div className="text-[10px] text-muted-foreground font-mono">
                        سيريال: {line.serialCodes.join(", ")}
                      </div>
                    ) : null}
                    {line.lotCode ? (
                      <div className="text-[10px] text-muted-foreground font-mono">
                        تشغيلة: {line.lotCode}
                      </div>
                    ) : null}
                  </td>
                  <td className={cn(CELL, "text-center font-semibold")}>{line.size}</td>
                  <td className={cn(CELL, "overflow-hidden")}>
                    <ColorSwatch color={line.color} hex={line.hex} />
                  </td>
                  <td className={CELL}>
                    <QtyCell line={line} onQty={onQty} onQtyStep={onQtyStep} onActivate={onActivate} overStock={overStock} />
                  </td>
                  <td className={cn(CELL, "num text-center")}>{line.price.toFixed(2)}</td>
                  <td className={cn(CELL, line.discount > 0 && "bg-amber-50")}>
                    <div
                      className="flex items-center justify-center gap-0.5"
                      title={line.discount > 0 ? `قيمة الخصم على الصنف ${fmtMoney(line.discount)}` : "نسبة الخصم على الصنف"}
                    >
                      <input
                        type="number"
                        min={0}
                        max={maxDiscount}
                        value={line.discountPct}
                        onFocus={() => onActivate(line.lineId)}
                        onChange={(e) => onDiscount(line.lineId, e.target.value)}
                        className={cn(
                          "num h-7 w-11 @max-[860px]:w-8 rounded-none border border-input bg-background text-center text-[13px] outline-none focus:ring-1 focus:ring-ring",
                          NO_SPINNER,
                        )}
                        aria-label={`نسبة الخصم على ${line.name}`}
                      />
                      <span className="text-[11px] text-muted-foreground">%</span>
                    </div>
                  </td>
                  <td className={cn(CELL, "num text-center font-bold")}>{lineTotal.toFixed(2)}</td>
                  <td className={cn(CELL, "text-center")}>
                    {/* مربع الحذف يظهر في صفوف المنتجات المضافة فقط */}
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      className="h-7 w-7 border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive"
                      onClick={(e) => {
                        e.stopPropagation();
                        onRemove(line);
                      }}
                      aria-label={`حذف ${line.name}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>

          <tfoot className="sticky bottom-0 z-10">
            <tr className="h-8 font-bold">
              <td colSpan={5} className={cn(HCELL, "text-start")}>
                الإجمالي الكامل
              </td>
              <td className={cn(HCELL, "num text-center")}>{fmtInt(totals?.pieces ?? 0)}</td>
              <td className={HCELL} />
              <td className={cn(HCELL, "num text-center")}>{discountTotal > 0 ? "-" : ""}{fmtNumber(discountTotal)}</td>
              <td className={cn(HCELL, "num text-center")}>{fmtNumber(totals?.total ?? 0)}</td>
              <td className={HCELL} />
            </tr>
          </tfoot>
        </table>
        </div>

        {children}
      </div>
    </div>
  );
}