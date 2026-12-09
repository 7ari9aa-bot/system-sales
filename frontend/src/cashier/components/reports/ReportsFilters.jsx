import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { FIELD_LABEL, FIELD_SELECT, FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";
import { PERIODS } from "@/cashier/lib/uiConstants";
import { useId } from "react";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";


// فلاتر التقارير: الفترة الزمنية. (فلتر التصنيف يعود مع تقارير الأصناف والأرباح والمخزون حين تُربط بالخادم.)
export default function ReportsFilters({ period, onPeriod, onReset, disabled = false }) {
  const t = useOptionalT();
  const id = useId();
  // Period is the default view, not an active filter: counting it always
  // showed a reset for a state the owner never changed (E-37).
  const activeCount = period !== "7d" ? 1 : 0;

  return (
    <FilterPanel
      className={FILTER_PANEL}
      headerClassName={FILTER_PANEL_HEADER}
      contentClassName={FILTER_PANEL_CONTENT}
      activeCount={activeCount}
      onReset={onReset}
    >
      <div className="grid gap-[3px] sm:grid-cols-3">
        <div>
          <Label htmlFor={id} className={FIELD_LABEL}>{localize(t, "cashier.reports.filter.period", "الفترة")}</Label>
          <Select value={period} onValueChange={onPeriod} disabled={disabled}>
            <SelectTrigger id={id} className={FIELD_SELECT}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PERIODS.map((p) => (
                <SelectItem key={p.key} value={p.key}>
                  {localize(t, `cashier.reports.period.${p.key}`, p.label)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
    </FilterPanel>
  );
}