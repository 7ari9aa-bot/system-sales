import { ArrowDown, ArrowUp, ArrowUpDown, Inbox } from "lucide-react";
import { useState } from "react";
import { cn } from "@/cashier/lib/utils";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import { useOptionalT } from "@/lib/i18n";

// 10-row scope (HAMED correction): only drawn tables (sales/returns/
// exchange logs pass minRows={10}) pad to 10 numbered rows. Every other
// table is normal — real rows only, no filler, no 10-row scroll cap.
export const TABLE_VISIBLE_ROWS = 10;
export const TABLE_ROW_HEIGHT_PX = 34;
export const TABLE_SCROLL_MAX_HEIGHT_PX = 32 + TABLE_VISIBLE_ROWS * TABLE_ROW_HEIGHT_PX;

const HEAD_CELL = "h-8 whitespace-nowrap px-2.5 text-[11px] font-semibold text-muted-foreground";
const BODY_CELL = "h-[34px] px-2.5 py-0 text-[13px]";

// columns: [{ key, header, render?, sortValue?, align?, className?, headerClassName?, wrap?, sortable? }]
// pageSize is accepted for caller compatibility and ignored. minRows>0 is
// the opt-in drawn-table contract (pad to minRows numbered rows).
export default function DataTable({
  columns,
  rows,
  rowKey = (row) => row.id,
  pageSize = TABLE_VISIBLE_ROWS,
  minRows = 0,
  initialSort = null,
  emptyTitle,
  emptyDescription,
  emptyAction = null,
  loading = false,
  loadingLabel,
  onRowClick,
  rowClassName,
  toolbar = null,
  footerNote = null,
  className,
  tableClassName,
  toolbarClassName,
  footerClassName,
}) {
  void pageSize;
  const t = useOptionalT();
  const shownLoadingLabel = loadingLabel ?? t("common.loading", "جارٍ تحميل البيانات…");
  const shownEmptyTitle = emptyTitle ?? t("cashier.shared.noResults", "لا توجد نتائج مطابقة");
  const shownEmptyDescription = emptyDescription ?? t("cashier.shared.noResultsHint", "حاول تغيير الفلاتر أو البحث بكلمة أخرى.");
  const [sort, setSort] = useState(initialSort ? { key: initialSort, dir: "asc" } : null);

  const sorted = [...rows];
  if (sort) {
    const col = columns.find((c) => c.key === sort.key);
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
  const fillerCount = Math.max(0, minRows - sorted.length);
  const isLoading = loading && rows.length === 0;
  const isEmpty = !loading && rows.length === 0;

  function toggleSort(key) {
    setSort((prev) => {
      if (!prev || prev.key !== key) return { key, dir: "asc" };
      return { key, dir: prev.dir === "asc" ? "desc" : "asc" };
    });
  }

  return (
    <div className={cn("relative flex min-h-0 flex-col overflow-hidden rounded-2xl border shadow-card border-border bg-card", isEmpty && minRows === 0 ? "flex-none" : "flex-1", className)}>
      {toolbar && <div className={cn("border-b border-border px-2.5 py-1.5", toolbarClassName)}>{toolbar}</div>}

      <div
        className={cn("relative min-h-0 overflow-auto scroll-slim", isEmpty && minRows === 0 ? "h-[190px] flex-none" : "flex-1")}
        style={{ maxHeight: minRows > 0 && sorted.length > minRows ? TABLE_SCROLL_MAX_HEIGHT_PX : undefined }}
        data-testid={isLoading ? "data-table-loading" : undefined}
        role={isLoading ? "status" : undefined}
        aria-busy={isLoading || undefined}
        aria-live={isLoading ? "polite" : undefined}
      >
        {isLoading && <span className="sr-only">{shownLoadingLabel}</span>}
        <table className={cn("w-full min-w-full border-collapse", minRows > 0 && sorted.length <= minRows && "h-full", tableClassName)}>
          <thead className="sticky top-0 z-10">
            <tr className="bg-muted">
              <th scope="col" className={cn(HEAD_CELL, "num w-10 text-center")}>{t("cashier.returns.colIndex", "م")}</th>
              {columns.map((col) => (
                <th
                  key={col.key}
                  scope="col"
                  aria-sort={sort?.key === col.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
                  className={cn(
                    HEAD_CELL,
                    col.align === "center" && "text-center",
                    col.align === "end" && "text-left",
                    col.headerClassName,
                  )}
                >
                  {col.sortable === false || isLoading ? (
                    col.header
                  ) : (
                    <button
                      type="button"
                      onClick={() => toggleSort(col.key)}
                      className="inline-flex h-8 items-center gap-1 transition-colors hover:text-foreground"
                    >
                      {col.header}
                      {sort?.key === col.key ? (
                        sort.dir === "asc" ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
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
              ? Array.from({ length: minRows > 0 ? minRows : 5 }).map((_, rowIndex) => (
                  <tr key={rowIndex} className="border-b border-border/70">
                    <td className={cn(BODY_CELL, "num text-center text-xs text-muted-foreground")}>{rowIndex + 1}</td>
                    {columns.map((col, colIndex) => (
                      <td key={col.key} className={BODY_CELL}>
                        <span
                          aria-hidden="true"
                          className={cn(
                            "block h-3 animate-pulse rounded-none bg-muted",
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
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                    className={cn(
                      "border-b border-border/70 transition-colors hover:bg-accent/40",
                      onRowClick && "cursor-pointer",
                      typeof rowClassName === "function" ? rowClassName(row) : rowClassName,
                    )}
                  >
                    <td className={cn(BODY_CELL, "num text-center text-xs text-muted-foreground")}>{index + 1}</td>
                    {columns.map((col) => (
                      <td
                        key={col.key}
                        className={cn(
                          BODY_CELL,
                          col.wrap ? "whitespace-normal" : "whitespace-nowrap",
                          col.align === "center" && "text-center",
                          col.align === "end" && "text-left",
                          col.className,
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
                  <tr key={`filler-${index}`} data-filler-row="true" className="border-b border-border/70 text-muted-foreground/70">
                    <td className={cn(BODY_CELL, "num text-center text-xs")}>{index + 1}</td>
                    {columns.map((col) => (
                      <td key={col.key} className={cn(BODY_CELL, "text-center")}>—</td>
                    ))}
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>

      {isEmpty && (
        // Centered inside the table surface (below the sticky head), not
        // stranded under a tall white void.
        <div className="pointer-events-none absolute inset-x-0 bottom-9 top-8 flex items-center justify-center">
          <div className="pointer-events-auto">
            <EmptyState compact icon={Inbox} title={shownEmptyTitle} description={shownEmptyDescription} action={emptyAction} />
          </div>
        </div>
      )}

      <div className={cn("flex flex-wrap items-center justify-between gap-2 border-t border-border px-2.5 py-1.5", footerClassName)}>
        <p className="num text-[11px] text-muted-foreground">
          {t("cashier.shared.showing", {
            from: sorted.length === 0 ? 0 : 1,
            to: sorted.length,
            total: sorted.length,
            _fallback: "عرض {from}–{to} من {total} نتيجة",
          })}
          {footerNote ? ` • ${footerNote}` : ""}
        </p>
      </div>
    </div>
  );
}
