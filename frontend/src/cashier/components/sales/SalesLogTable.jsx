import { useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { cn } from "@/cashier/lib/utils";

// Rows carry their sublines (items, ETA, net), sticky head, the table
// scrolls inside its card only (thin scrollbar) and fills whatever height
// the page gives it. First column is the invoice (far right in RTL),
// actions last (far left). Sticky lives on the th cells, not the thead:
// sticky thead + border-collapse clips the header and lets rows slide
// over it; border-separate + a shadow seal keep it opaque and unclipped.
const TH =
  "sticky top-0 z-10 whitespace-nowrap border-b border-[var(--ds-line)] bg-white px-2 py-2 text-start text-[12px] font-semibold leading-[18px] text-[var(--ds-ink-muted)] shadow-[0_1px_0_var(--ds-line)] xl:px-2.5";
const TD = "h-11 whitespace-nowrap border-b border-[var(--ds-line)] px-2 py-2 align-middle text-[13px] xl:px-2.5 xl:text-[14px] leading-[22px]";

export default function SalesLogTable({
  columns,
  rows,
  onRowClick,
  rowKey = (row) => row.id,
  empty = null,
  loading = false,
  loadingLabel = "جارٍ تحميل الفواتير…",
  footer = null,
}) {
  const [sort, setSort] = useState(null);
  const sorted = [...rows];
  if (sort) {
    const col = columns.find((c) => c.key === sort.key);
    if (col) {
      sorted.sort((a, b) => {
        const va = col.sortValue ? col.sortValue(a) : a[col.key];
        const vb = col.sortValue ? col.sortValue(b) : b[col.key];
        const cmp =
          typeof va === "number" && typeof vb === "number"
            ? va - vb
            : String(va ?? "").localeCompare(String(vb ?? ""), "ar");
        return sort.dir === "asc" ? cmp : -cmp;
      });
    }
  }
  const isLoading = loading && rows.length === 0;

  function toggleSort(key) {
    setSort((prev) =>
      !prev || prev.key !== key ? { key, dir: "asc" } : { key, dir: prev.dir === "asc" ? "desc" : "asc" },
    );
  }

  return (
    <section
      aria-label="فواتير البيع"
      className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-[var(--ds-line)] bg-white"
    >
      <div
        className="scroll-slim min-h-0 flex-1 overflow-auto"
        data-testid={isLoading ? "sales-log-loading" : undefined}
        role={isLoading ? "status" : undefined}
        aria-busy={isLoading || undefined}
        aria-live={isLoading ? "polite" : undefined}
      >
        {isLoading && <span className="sr-only">{loadingLabel}</span>}
        {!isLoading && rows.length === 0 && empty ? (
          empty
        ) : (
          <table className="w-full min-w-[920px] table-fixed border-separate border-spacing-0">
            <colgroup>{columns.map((col) => <col key={col.key} style={col.width ? { width: col.width } : undefined} />)}</colgroup>
            <thead>
              <tr>
                {columns.map((col) => (
                  <th
                    key={col.key}
                    scope="col"
                    className={cn(TH, col.align === "end" && "text-end", col.align === "center" && "text-center")}
                  >
                    {col.sortable === false || isLoading ? (
                      <span className="block truncate" title={typeof col.header === "string" ? col.header : undefined}>
                        {col.header}
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => toggleSort(col.key)}
                        className="flex max-w-full items-center gap-1 hover:text-[var(--ds-ink)]"
                        aria-label={`فرز حسب ${typeof col.header === "string" ? col.header : col.key}`}
                      >
                        <span className="truncate">{col.header}</span>
                        {sort?.key === col.key ? (
                          sort.dir === "asc" ? (
                            <ArrowUp className="h-3 w-3 shrink-0" aria-hidden="true" />
                          ) : (
                            <ArrowDown className="h-3 w-3 shrink-0" aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown className="h-3 w-3 shrink-0 opacity-40" aria-hidden="true" />
                        )}
                      </button>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 8 }).map((_, rowIndex) => (
                    <tr key={rowIndex} aria-hidden="true">
                      {columns.map((col, colIndex) => (
                        <td key={col.key} className={TD}>
                          <span
                            className={cn(
                              "block h-3.5 animate-pulse rounded bg-[var(--ds-neutral-soft)]",
                              (rowIndex + colIndex) % 3 === 0 ? "w-1/2" : (rowIndex + colIndex) % 3 === 1 ? "w-3/4" : "w-2/3",
                            )}
                          />
                        </td>
                      ))}
                    </tr>
                  ))
                : sorted.map((row) => (
                    <tr
                      key={rowKey(row)}
                      tabIndex={0}
                      onClick={() => onRowClick?.(row)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") onRowClick?.(row);
                      }}
                      className={cn(
                        "cursor-pointer hover:bg-[var(--ds-surface-subtle)] focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--ds-focus)]",
                        row.status === "cancelled" && "text-[var(--ds-ink-muted)]",
                      )}
                    >
                      {columns.map((col) => (
                        <td
                          key={col.key}
                          className={cn(TD, col.align === "end" && "text-end", col.align === "center" && "text-center", col.className)}
                        >
                          {col.render ? col.render(row) : row[col.key]}
                        </td>
                      ))}
                    </tr>
                  ))}
            </tbody>
          </table>
        )}
      </div>
      {footer}
    </section>
  );
}
