import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";
import { PERIODS } from "@/cashier/lib/uiConstants";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

// لوحة فلاتر التقارير الواحدة: الفترة (جاهزة أو مخصصة من–إلى) والمقارنة
// بالفترة السابقة، وجنبها حقول التقرير المفتوح إن كان له فلاتر (العلامة
// والموسم والخامة للربح ونسبة البيع) — لوحة واحدة بعنوان واحد ومسح واحد.
const ALL_PERIODS = [...PERIODS, { key: "custom", label: "" }];

export default function ReportsFilters({
  period, onPeriod, onReset, children = null, extraActiveCount = 0,
  custom = { from: "", to: "" }, onCustom = null,
  compare = false, onCompare = null, rangeText = "",
}) {
  const t = useOptionalT();
  const L = (key, ar, vars) => localize(t, `cashier.reports.${key}`, ar, vars);
  // Period is the default view, not an active filter: counting it always
  // showed a reset for a state the owner never changed (E-37).
  const activeCount = (period !== "7d" ? 1 : 0) + extraActiveCount;
  const dateInput = "h-9 rounded-lg border border-[#cfdadd] bg-white px-2 text-sm text-[#17242b] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0d5c52]";

  return (
    <FilterPanel
      className={FILTER_PANEL}
      headerClassName={FILTER_PANEL_HEADER}
      contentClassName={FILTER_PANEL_CONTENT}
      activeCount={activeCount}
      onReset={onReset}
    >
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg bg-[#f1f4f5] p-0.5" role="group" aria-label={L("filter.period", "الفترة")}>
          {ALL_PERIODS.map((p) => (
            <button
              key={p.key}
              type="button"
              aria-pressed={period === p.key}
              onClick={() => onPeriod(p.key)}
              className={`h-8 rounded-md px-3 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#0d5c52] ${
                period === p.key ? "bg-white font-semibold text-[#17242b] shadow-sm" : "text-[#5b6d74] hover:text-[#17242b]"
              }`}
            >
              {p.key === "custom" ? L("period.custom", "فترة مخصصة") : localize(t, `cashier.reports.period.${p.key}`, p.label)}
            </button>
          ))}
        </div>

        {period === "custom" && onCustom ? (
          <span className="flex items-center gap-1.5">
            <input
              type="date" className={dateInput} value={custom.from}
              aria-label={L("filter.from", "من تاريخ")}
              onChange={(e) => onCustom({ ...custom, from: e.target.value })}
            />
            <span className="text-xs text-[#5b6d74]">{L("filter.to", "إلى")}</span>
            <input
              type="date" className={dateInput} value={custom.to}
              aria-label={L("filter.until", "إلى تاريخ")}
              onChange={(e) => onCustom({ ...custom, to: e.target.value })}
            />
          </span>
        ) : null}

        {onCompare ? (
          <label className="flex cursor-pointer items-center gap-1.5 text-sm text-[#5b6d74]">
            <input
              type="checkbox" checked={compare}
              onChange={(e) => onCompare(e.target.checked)}
              className="h-4 w-4 accent-[#0d5c52]"
            />
            {L("filter.compare", "مقارنة بالفترة السابقة")}
          </label>
        ) : null}

        {rangeText ? <span className="text-xs leading-[18px] text-[#5b6d74]">{rangeText}</span> : null}
      </div>
      {children ? <div className="mt-3 grid gap-3 sm:grid-cols-3">{children}</div> : null}
    </FilterPanel>
  );
}
