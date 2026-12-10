import { useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Inbox } from "lucide-react";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import { cn } from "@/cashier/lib/utils";

// Density contract: exactly 10 numbered rows visible by default (numbered
// filler slots with "—" when short/empty), internal scroll beyond 10, no
// pagination. Row height 34px, header 32px, square panel.
const VISIBLE_ROWS = 10;
const SCROLL_MAX_HEIGHT_PX = 32 + VISIBLE_ROWS * 34;

const TH = "h-8 whitespace-nowrap bg-[#F6F0E6] px-2.5 py-0 text-right align-middle text-[11px] font-bold text-muted-foreground";
const TD = "num h-[34px] whitespace-nowrap border-t border-[#efe7da] px-2.5 py-0 text-[13px]";

// جدول سجل المبيعات: رأس رملي، صفوف بخطوط رفيعة، وشريط برتقالي على حافة الصف عند المرور.
// columns: [{ key, header, render?, sortValue?, align?, className? }]
// pageSize is accepted for caller compatibility; visible rows are fixed at 10.
export default function SalesLogTable({
  columns,
  rows,
  onRowClick,
  rowKey = (row) => row.id,
  pageSize = VISIBLE_ROWS,
  emptyTitle = "لا توجد نتائج مطابقة",
  emptyDescription = "",
  emptyAction = null,
  loading = false,
  loadingLabel = "جارٍ تحميل الفواتير…",
}) {
  void pageSize;
  const [sort, setSort] = useState(null);

  const sortable = columns.filter((c) => c.sortable !== false && c.key);
  const sorted = [...rows];
  if (sort) {
    const col = sortable.find((c) => c.key === sort.key);
    if (col) {
      sorted.sort((a, b) => {
        const va = col.sortValue ? col.sortValue(a) : a[col.key];
        const vb = col.sortValue ? col.sortValue(b) : b[col.key];
        if (typeof va === "number" && typeof vb === "number") return sort.dir === "asc" ? va - vb : vb - va;
        return sort.dir === "asc"
          ? String(va ?? "").localeCompare(String(vb ?? ""), "ar")
          : String(vb ?? "").localeCompare(String(va ?? ""), "ar");
      });
    }
  }
  const fillerCount = Math.max(0, VISIBLE_ROWS - sorted.length);
  const isLoading = loading && rows.length === 0;
  const isEmpty = !loading && rows.length === 0;

  function toggleSort(key) {
    setSort((prev) => (!prev || prev.key !== key ? { key, dir: "asc" } : { key, dir: prev.dir === "asc" ? "desc" : "asc" }));
  }

  return (
    <div className="overflow-hidden rounded-none border border-t-2 border-[#efe7da] border-t-[#F97316] bg-card">
      <div
        className="overflow-auto scroll-slim"
        style={{ maxHeight: SCROLL_MAX_HEIGHT_PX }}
        data-testid={isLoading ? "sales-log-loading" : undefined}
        role={isLoading ? "status" : undefined}
        aria-busy={isLoading || undefined}
        aria-live={isLoading ? "polite" : undefined}
      >
        {isLoading && <span className="sr-only">{loadingLabel}</span>}
        <table className="w-full border-collapse">
          <thead className="sticky top-0 z-10">
            <tr>
              <th scope="col" className={cn(TH, "num w-10 text-center")}>م</th>
              {columns.map((col) => (
                <th
                  key={col.key}
                  scope="col"
                  className={cn(TH, col.align === "center" && "text-center", col.align === "end" && "text-left")}
                >
                  {col.sortable === false || isLoading ? (
                    col.header
                  ) : (
                    <button
                      type="button"
                      onClick={() => toggleSort(col.key)}
                      className="inline-flex h-8 items-center gap-1 transition-colors hover:text-[#F97316]"
                    >
                      {col.header}
                      {sort?.key === col.key ? (
                        sort.dir === "asc" ? (
                          <ArrowUp className="h-3 w-3 text-[#F97316]" />
                        ) : (
                          <ArrowDown className="h-3 w-3 text-[#F97316]" />
                        )
                      ) : (
                        <ArrowUpDown className="h-3 w-3 opacity-40" />
                      )}
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading
              ? Array.from({ length: VISIBLE_ROWS }).map((_, rowIndex) => (
                  <tr key={rowIndex}>
                    <td className={cn(TD, "text-center text-xs text-muted-foreground")}>{rowIndex + 1}</td>
                    {columns.map((col, colIndex) => (
                      <td key={col.key} className={TD}>
                        <span
                          aria-hidden="true"
                          className={cn(
                            "block h-3 animate-pulse rounded-none bg-[#efe7da]",
                            (rowIndex + colIndex) % 3 === 0 ? "w-1/2" : (rowIndex + colIndex) % 3 === 1 ? "w-3/4" : "w-2/3",
                          )}
                        />
                      </td>
                    ))}
                  </tr>
                ))
              : sorted.map((row, index) => (
                  <tr
                    key={rowKey(row)}
                    onClick={() => onRowClick?.(row)}
                    className="group cursor-pointer transition-colors hover:bg-[#FFF7EE]"
                  >
                    <td className={cn(TD, "text-center text-xs text-muted-foreground")}>{index + 1}</td>
                    {columns.map((col, colIndex) => (
                      <td
                        key={col.key}
                        className={cn(
                          TD,
                          col.align === "center" && "text-center",
                          col.align === "end" && "text-left",
                          col.className,
                          colIndex === 0 && "transition-[box-shadow] duration-150 group-hover:shadow-[inset_-3px_0_0_#F97316]",
                        )}
                      >
                        {col.render ? col.render(row) : row[col.key]}
                      </td>
                    ))}
                  </tr>
                ))}
            {!isLoading &&
              Array.from({ length: fillerCount }).map((_, i) => {
                const index = sorted.length + i;
                return (
                  <tr key={`filler-${index}`} data-filler-row="true" className="text-muted-foreground/70">
                    <td className={cn(TD, "text-center text-xs")}>{index + 1}</td>
                    {columns.map((col) => (
                      <td key={col.key} className={cn(TD, "text-center")}>—</td>
                    ))}
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>

      {isEmpty && <EmptyState compact icon={Inbox} title={emptyTitle} description={emptyDescription} action={emptyAction} />}

      <div className="border-t border-[#efe7da] rounded-2xl border border-border bg-card shadow-card px-2.5 py-1.5">
        <p className="num text-[11px] text-muted-foreground">
          عرض {sorted.length === 0 ? 0 : 1}–{Math.min(VISIBLE_ROWS, sorted.length)} من {sorted.length} نتيجة
        </p>
      </div>
    </div>
  );
}
