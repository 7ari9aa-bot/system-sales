import { Search, X } from "lucide-react";
import { PAYMENT_FILTER_OPTIONS, SALES_STATUS_OPTIONS } from "@/cashier/api/salesLog";

const PERIODS = [
  { value: "today", label: "اليوم" },
  { value: "yesterday", label: "أمس" },
  { value: "week", label: "أسبوع" },
  { value: "month", label: "شهر" },
  { value: "custom", label: "مخصص" },
  { value: "all", label: "الكل" },
];

const CTL =
  "h-9 rounded-lg border border-[var(--ds-line-strong)] bg-white px-2 text-[14px] text-[var(--ds-ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";

/**
 * Search + period (Cairo days) + status + payment + shift. One row that
 * wraps; no labels stacked over fields eating the table's height.
 */
export default function SalesLogFilters({ filters, onChange, onReset, activeCount = 0, shifts = [] }) {
  const set = (patch) => onChange({ ...filters, ...patch });
  return (
    <div className="flex flex-wrap items-center gap-2" role="search">
      <div className="relative min-w-[200px] flex-1">
        <Search
          className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ds-ink-muted)]"
          aria-hidden="true"
        />
        <input
          id="sales-search"
          type="search"
          value={filters.term}
          onChange={(e) => set({ term: e.target.value })}
          placeholder="ابحث برقم الفاتورة، اسم العميل، الموبايل، الصنف، الباركود، أو آخر 4 أرقام بطاقة"
          aria-label="بحث في سجل المبيعات"
          className={`${CTL} w-full ps-9`}
        />
      </div>

      <div className="flex rounded-lg bg-[var(--ds-neutral-soft)] p-0.5" role="group" aria-label="الفترة">
        {PERIODS.map((p) => (
          <button
            key={p.value}
            type="button"
            aria-pressed={filters.period === p.value}
            onClick={() => set({ period: p.value })}
            className={`h-8 rounded-md px-2 text-[14px] xl:px-3 ${
              filters.period === p.value
                ? "bg-white font-semibold text-[var(--ds-ink)] shadow-[0_0_0_1px_var(--ds-line)]"
                : "text-[var(--ds-ink-muted)]"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>
      {filters.period === "custom" ? (
        <>
          <input
            type="date"
            value={filters.from}
            max={filters.to || undefined}
            onChange={(e) => set({ from: e.target.value })}
            aria-label="من تاريخ"
            className={`${CTL} num`}
          />
          <input
            type="date"
            value={filters.to}
            min={filters.from || undefined}
            onChange={(e) => set({ to: e.target.value })}
            aria-label="إلى تاريخ"
            className={`${CTL} num`}
          />
        </>
      ) : null}

      <select
        value={filters.status}
        onChange={(e) => set({ status: e.target.value })}
        aria-label="حالة الفاتورة"
        className={CTL}
      >
        {SALES_STATUS_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <select
        value={filters.payment}
        onChange={(e) => set({ payment: e.target.value })}
        aria-label="طريقة الدفع"
        className={CTL}
      >
        {PAYMENT_FILTER_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <select
        value={filters.sessionId}
        onChange={(e) => set({ sessionId: e.target.value })}
        aria-label="الوردية والكاشير"
        className={`${CTL} max-w-[220px]`}
      >
        <option value="">كل الورديات</option>
        {shifts.map((s) => (
          <option key={s.id} value={s.id}>
            {s.number}
            {s.cashierName ? ` · ${s.cashierName}` : ""}
            {s.status === "open" ? " · مفتوحة" : ""}
          </option>
        ))}
      </select>

      {activeCount > 0 ? (
        <button
          type="button"
          onClick={onReset}
          className="inline-flex h-9 items-center gap-1 px-2 text-[14px] font-semibold text-[var(--ds-action)]"
        >
          <X className="h-4 w-4" aria-hidden="true" />
          مسح الفلاتر ({activeCount})
        </button>
      ) : null}
    </div>
  );
}
