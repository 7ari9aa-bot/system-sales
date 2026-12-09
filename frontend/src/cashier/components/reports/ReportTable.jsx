import { LEDGER, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

// Density contract: exactly 10 numbered rows visible by default (numbered
// filler slots with "—" when short/empty), internal scroll beyond 10 with
// header + totals pinned. Row height 34px, header/totals 32px, square panel.
const VISIBLE_ROWS = 10;
const SCROLL_MAX_HEIGHT_PX = 32 + VISIBLE_ROWS * 34 + 32; // header + rows + totals

// جدول تقرير بنفس شكل جداول النظام: عنوان، رأس داكن، صفوف بخط شعري، وصف إجمالي — بلا ترقيم صفحات.
export default function ReportTable({ title, description, columns, rows, totals, footnote }) {
  const t = useOptionalT();
  const align = (value) => (value === "center" ? "text-center" : value === "end" ? "text-end" : "text-start");
  const fillerCount = Math.max(0, VISIBLE_ROWS - rows.length);
  const showTotals = Boolean(totals && rows.length > 0);

  return (
    <div className={cn(LEDGER, "rounded-none [&_tbody_tr:last-child]:border-b-0")}>
      {(title || description) && (
        <div className="border-b border-border px-2.5 py-1.5">
          {title && <h2 className="font-heading text-[13px] font-bold text-foreground">{title}</h2>}
          {description && <p className="mt-0.5 text-[11px] text-muted-foreground">{description}</p>}
        </div>
      )}

      <div
        className="overflow-auto scroll-slim"
        style={{ maxHeight: showTotals ? SCROLL_MAX_HEIGHT_PX : SCROLL_MAX_HEIGHT_PX - 32 }}
      >
        <table className="w-full min-w-[560px] border-collapse">
          {title ? <caption className="sr-only">{title}</caption> : null}
          <thead className="sticky top-0 z-10">
            <tr>
              <th scope="col" className={cn(TH, "num h-8 w-10 whitespace-nowrap px-2.5 py-0 text-center")}>م</th>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={cn(TH, "h-8 whitespace-nowrap px-2.5 py-0", align(c.align))}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={row.id ?? index}>
                <td className={cn(TD, "num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground")}>{index + 1}</td>
                {columns.map((c) => (
                  <td key={c.key} className={cn(TD, "h-[34px] whitespace-nowrap px-2.5 py-0", align(c.align), c.className)}>
                    {c.render ? c.render(row) : row[c.key]}
                  </td>
                ))}
              </tr>
            ))}
            {Array.from({ length: fillerCount }).map((_, i) => {
              const index = rows.length + i;
              return (
                <tr key={`filler-${index}`} data-filler-row="true" className="text-muted-foreground/70">
                  <td className={cn(TD, "num h-[34px] px-2.5 py-0 text-center text-xs")}>{index + 1}</td>
                  {columns.map((c) => (
                    <td key={c.key} className={cn(TD, "h-[34px] whitespace-nowrap px-2.5 py-0 text-center")}>—</td>
                  ))}
                </tr>
              );
            })}
          </tbody>
          {showTotals && (
            <tfoot className="sticky bottom-0 z-10">
              <tr className="border-t-2 border-t-[#33322E] bg-muted">
                <td className="num h-8 whitespace-nowrap px-2.5 py-0 text-center text-[12px] font-semibold text-foreground">—</td>
                {columns.map((c) => (
                  <td key={c.key} className={cn("num h-8 whitespace-nowrap px-2.5 py-0 text-[12px] font-semibold text-foreground", align(c.align))}>
                    {totals[c.key] ?? ""}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-[3px] border-t border-border px-2.5 py-1.5">
        <p className="num text-[11px] text-muted-foreground">
          {rows.length === 0
            ? localize(t, "cashier.reports.noDataPeriod", "لا توجد بيانات في هذه الفترة.")
            : `عرض ${1}–${Math.min(VISIBLE_ROWS, rows.length)} من ${rows.length} نتيجة`}
        </p>
        {footnote && <p className="num text-[11px] text-muted-foreground">{footnote}</p>}
      </div>
    </div>
  );
}
