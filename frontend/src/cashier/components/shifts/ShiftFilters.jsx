import { Label } from "@/cashier/components/ui/label";
import { Input } from "@/cashier/components/ui/input";
import { useT } from "@/lib/i18n";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { FIELD_LABEL, FIELD_SELECT, FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";

// فلاتر جدول الورديات: الموظف وحالة الوردية.
export default function ShiftFilters({
  employees = [],
  registers = [],
  employee,
  onEmployee,
  status,
  onStatus,
  register,
  onRegister,
  from,
  onFrom,
  to,
  onTo,
  search,
  onSearch,
  onReset,
}) {
  const t = useT();
  const activeCount = [employee, status, register, from, to, search].filter(Boolean).length;

  return (
    <FilterPanel
      className={FILTER_PANEL}
      headerClassName={FILTER_PANEL_HEADER}
      contentClassName={FILTER_PANEL_CONTENT}
      activeCount={activeCount}
      onReset={onReset}
    >
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
        <div>
          <Label className={FIELD_LABEL}>الموظف</Label>
          <Select value={employee || "all"} onValueChange={onEmployee}>
            <SelectTrigger className={FIELD_SELECT}>
              <SelectValue placeholder="كل الموظفين" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">كل الموظفين</SelectItem>
              {employees.map((e) => (
                <SelectItem key={e.id} value={e.id}>
                  {e.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div>
          <Label className={FIELD_LABEL}>حالة الوردية</Label>
          <Select value={status || "all"} onValueChange={onStatus}>
            <SelectTrigger className={FIELD_SELECT}>
              <SelectValue placeholder="كل الحالات" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">كل الحالات</SelectItem>
              <SelectItem value="open">مفتوحة</SelectItem>
              <SelectItem value="closed">مغلقة</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div>
          <Label className={FIELD_LABEL}>{t("cashier.vault.colRegister")}</Label>
          <Select value={register || "all"} onValueChange={onRegister}>
            <SelectTrigger className={FIELD_SELECT}>
              <SelectValue placeholder={t("cashier.shifts.allRegisters")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("cashier.shifts.allRegisters")}</SelectItem>
              {registers.map((name) => (
                <SelectItem key={name} value={name}>{name}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label className={FIELD_LABEL}>{t("cashier.shifts.from")}</Label>
          <Input type="date" dir="ltr" className="num h-9" value={from} onChange={(e) => onFrom(e.target.value)} />
        </div>
        <div>
          <Label className={FIELD_LABEL}>{t("cashier.shifts.to")}</Label>
          <Input type="date" dir="ltr" className="num h-9" value={to} onChange={(e) => onTo(e.target.value)} />
        </div>
        <div>
          <Label className={FIELD_LABEL}>بحث</Label>
          <Input className="h-9" value={search} onChange={(e) => onSearch(e.target.value)} placeholder={t("cashier.shifts.search")} />
        </div>
      </div>
    </FilterPanel>
  );
}