import { LEDGER, TD, TH } from "@/cashier/components/ui-kit/ledgerStyles";
import { cn } from "@/cashier/lib/utils";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { fmtInt } from "@/cashier/lib/format";

// Reports are not drawn tables: normal rows only, no 10-row filler
// (HAMED 10-row scope correction).

/**
 * Empty report, distributed over the full height (HAMED: white, fill the
 * screen with real content, no stretched empty card): title + what the
 * report measures, the honest empty message with its next step, and the
 * report's own columns listed over the remaining height — each column the
 * owner will see once data exists, with "—" instead of a fake zero.
 */
export function ReportEmptyState({ title, description, message, columns = [], footnote }) {
  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-border bg-white">
      <div className="shrink-0 border-b border-border px-4 py-3">
        <h2 className="font-heading text-[13px] font-bold text-foreground">{title}</h2>
        {description ? <p className="mt-0.5 text-[11px] leading-[18px] text-muted-foreground">{description}</p> : null}
      </div>
      <div className="grid min-h-0 flex-1 md:grid-cols-2">
        <div className="flex min-h-0 flex-col justify-between gap-4 border-border p-4 md:border-e">
          <p className="max-w-md text-sm leading-6 text-foreground" role="status">{message}</p>
          {footnote ? <p className="text-[11px] leading-[18px] text-muted-foreground">{footnote}</p> : null}
        </div>
        {columns.length ? (
          <ul className="flex min-h-0 flex-col overflow-y-auto scroll-slim px-4" aria-label={title}>
            {columns.map((c) => (
              <li key={c.key ?? c.header} className="flex min-h-[34px] flex-1 items-center justify-between gap-3 border-b border-border/70 py-1.5 last:border-b-0">
                <span className="text-[12px] font-semibold text-foreground">{c.header}</span>
                <span className="num text-[12px] text-muted-foreground" aria-hidden="true">—</span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  );
}

// جدول تقرير بنفس شكل جداول النظام: عنوان، رأس داكن، صفوف بخط شعري، وصف إجمالي — بلا ترقيم صفحات.
export default function ReportTable({ title, description, columns, rows, totals, footnote }) {
  const t = useOptionalT();
  const align = (value) => (value === "center" ? "text-center" : value === "end" ? "text-end" : "text-start");
  const showTotals = Boolean(totals && rows.length > 0);

  if (rows.length === 0) {
    return (
      <ReportEmptyState
        title={title}
        description={description}
        message={localize(t, "cashier.reports.noDataPeriod", "لا توجد بيانات في هذه الفترة.")}
        columns={columns}
        footnote={footnote}
      />
    );
  }

  return (
    <div className={cn(LEDGER, "flex min-h-0 flex-col bg-white [&_tbody_tr:last-child]:border-b-0")}>
      {(title || description) && (
        <div className="shrink-0 border-b border-border px-2.5 py-1.5">
          {title && <h2 className="font-heading text-[13px] font-bold text-foreground">{title}</h2>}
          {description && <p className="mt-0.5 text-[11px] text-muted-foreground">{description}</p>}
        </div>
      )}

      <div className="min-h-0 overflow-auto scroll-slim [scroll-padding-bottom:2.5rem]">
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
                <td className={cn(TD, "num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground")}>{fmtInt(index + 1)}</td>
                {columns.map((c) => (
                  <td key={c.key} className={cn(TD, "h-[34px] whitespace-nowrap px-2.5 py-0", align(c.align), c.className)}>
                    {c.render ? c.render(row) : row[c.key]}
                  </td>
                ))}
              </tr>
            ))}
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

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-border px-2.5 py-1.5">
        <p className="num text-[11px] text-muted-foreground">
          {localize(t, "cashier.reports.showingRange", "عرض {from}–{to} من {total} نتيجة", {
            from: fmtInt(1),
            to: fmtInt(rows.length),
            total: fmtInt(rows.length),
          })}
        </p>
        {footnote && <p className="num text-[11px] text-muted-foreground">{footnote}</p>}
      </div>
    </div>
  );
}
