import { LEDGER, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// جدول تقرير بنفس شكل جداول النظام: عنوان، رأس داكن، صفوف بخط شعري، وصف إجمالي — بلا ترقيم.
export default function ReportTable({ title, description, columns, rows, totals, footnote }) {
  const t = useOptionalT();
  const align = (value) => (value === "center" ? "text-center" : value === "end" ? "text-end" : "text-start");

  return (
    <div className={cn(LEDGER, "[&_tbody_tr:last-child]:border-b-0")}>
      {(title || description) && (
        <div className="border-b border-border px-3.5 py-2">
          {title && <h2 className="font-heading text-[13px] font-bold text-foreground">{title}</h2>}
          {description && <p className="mt-0.5 text-[11px] text-muted-foreground">{description}</p>}
        </div>
      )}

      <div className="overflow-x-auto scroll-slim">
        <table className="w-full min-w-[560px]">
          {title ? <caption className="sr-only">{title}</caption> : null}
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={cn(TH, "whitespace-nowrap px-2.5", align(c.align))}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="px-3.5 py-10 text-center text-[12px] text-muted-foreground">
                  {localize(t, "cashier.reports.noDataPeriod", "لا توجد بيانات في هذه الفترة.")}
                </td>
              </tr>
            ) : (
              rows.map((row, index) => (
                <tr key={row.id ?? index}>
                  {columns.map((c) => (
                    <td key={c.key} className={cn(TD, "whitespace-nowrap", align(c.align), c.className)}>
                      {c.render ? c.render(row) : row[c.key]}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
          {totals && rows.length > 0 && (
            <tfoot>
              <tr className="border-t-2 border-t-[#33322E] bg-muted">
                {columns.map((c) => (
                  <td key={c.key} className={cn("num whitespace-nowrap px-2.5 py-2.5 text-[12px] font-semibold text-foreground", align(c.align))}>
                    {totals[c.key] ?? ""}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {footnote && <p className="num border-t border-border px-3.5 py-2 text-[11px] text-muted-foreground">{footnote}</p>}
    </div>
  );
}