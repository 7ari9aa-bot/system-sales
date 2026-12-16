import { Search } from "lucide-react";
import { useId } from "react";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { FIELD, FIELD_LABEL, FIELD_SELECT, FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";
import { ACTIVITY_TYPES } from "@/cashier/lib/format";

// فلاتر سجل العمليات: بحث برقم المستند أو التفاصيل أو الموظف، نوع العملية، الموظف، ونطاق التاريخ.
// كلها تُرسل للسيرفر، فالفلتر يصل لعمليات أقدم من المعروض حاليًا.
export default function ActivityLogFilters({ term, onTerm, type, onType, employee, onEmployee, employeesList, from, onFrom, to, onTo, onReset }) {
  const t = useOptionalT();
  const uid = useId();
  const L = (k, ar) => localize(t, `cashier.activity.${k}`, ar);
  const activeCount = [type, employee, from, to].filter(Boolean).length + (term ? 1 : 0);

  return (
    <FilterPanel
      className={FILTER_PANEL}
      headerClassName={FILTER_PANEL_HEADER}
      contentClassName={FILTER_PANEL_CONTENT}
      activeCount={activeCount}
      onReset={onReset}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="sm:col-span-2 lg:col-span-3">
          <Label htmlFor={`${uid}-q`} className={FIELD_LABEL}>{L("filter.search", "بحث برقم المستند أو التفاصيل أو الموظف")}</Label>
          <div className="relative">
            <Search className="pointer-events-none absolute start-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input id={`${uid}-q`} value={term} onChange={(e) => onTerm(e.target.value)} placeholder={L("filter.searchPlaceholder", "POS-RET، مورد، منى")} className={`${FIELD} ps-6`} />
          </div>
        </div>

        <div>
          <Label htmlFor={`${uid}-type`} className={FIELD_LABEL}>{L("filter.type", "نوع العملية")}</Label>
          <Select value={type || "all"} onValueChange={onType}>
            <SelectTrigger id={`${uid}-type`} className={FIELD_SELECT}>
              <SelectValue placeholder={L("filter.allTypes", "كل العمليات")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{L("filter.allTypes", "كل العمليات")}</SelectItem>
              {Object.entries(ACTIVITY_TYPES).map(([key, entry]) => (
                <SelectItem key={key} value={key}>
                  {localize(t, `cashier.activity.type.${key}`, entry.label)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div>
          <Label htmlFor={`${uid}-emp`} className={FIELD_LABEL}>{L("filter.employee", "الموظف")}</Label>
          <Select value={employee || "all"} onValueChange={onEmployee}>
            <SelectTrigger id={`${uid}-emp`} className={FIELD_SELECT}>
              <SelectValue placeholder={L("filter.allEmployees", "كل الموظفين")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{L("filter.allEmployees", "كل الموظفين")}</SelectItem>
              {employeesList.map((e) => (
                <SelectItem key={e.id} value={e.id}>
                  {e.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label htmlFor={`${uid}-from`} className={FIELD_LABEL}>{L("filter.from", "من تاريخ")}</Label>
            <Input id={`${uid}-from`} type="date" lang="ar-EG" value={from} max={to || undefined} onChange={(e) => onFrom(e.target.value)} className={FIELD} />
          </div>
          <div>
            <Label htmlFor={`${uid}-to`} className={FIELD_LABEL}>{L("filter.to", "إلى تاريخ")}</Label>
            <Input id={`${uid}-to`} type="date" lang="ar-EG" value={to} min={from || undefined} onChange={(e) => onTo(e.target.value)} className={FIELD} />
          </div>
        </div>
      </div>
    </FilterPanel>
  );
}
