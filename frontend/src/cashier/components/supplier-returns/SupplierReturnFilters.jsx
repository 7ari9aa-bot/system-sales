import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { RETURN_STATUS_LABEL, SETTLEMENT_LABEL } from "@/cashier/api/purchasingAdapter";
import { useOptionalT } from "@/lib/i18n";

const pick = (value, set) => set(value === "all" ? "" : value);

// فلاتر مرتجعات الموردين في سطر واحد: بحث، مورد، تسوية، قرار، ونطاق تاريخ
// بحدود يوم القاهرة (return_date تاريخ محل، شامل الطرفين).
export default function SupplierReturnFilters({
  term, onTerm, supplierId, onSupplier, settlement, onSettlement,
  status, onStatus, dateFrom, onDateFrom, dateTo, onDateTo, onReset, suppliers = [],
}) {
  const t = useOptionalT();
  const activeCount = [term.trim(), supplierId, settlement, status, dateFrom, dateTo].filter(Boolean).length;
  const select = (label, value, onChange, all, options) => (
    <div className="flex-none">
      <Label className="mb-1 block text-[12px] font-semibold text-muted-foreground">{label}</Label>
      <Select value={value || "all"} onValueChange={(v) => pick(v, onChange)}>
        <SelectTrigger className="h-9 min-w-[150px] bg-white"><SelectValue placeholder={all} /></SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{all}</SelectItem>
          {options.map(([k, text]) => <SelectItem key={k} value={k}>{text}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  );
  const dateField = (label, value, onChange) => (
    <div className="flex-none">
      <Label className="mb-1 block text-[12px] font-semibold text-muted-foreground">{label}</Label>
      <Input type="date" dir="ltr" value={value} onChange={(e) => onChange(e.target.value)} className="num h-9 bg-white" />
    </div>
  );
  return (
    <section aria-label={t("sret.filters", "فلاتر المرتجعات")} className="flex flex-none items-end gap-2 overflow-x-auto pb-0.5 scroll-slim">
      <div className="min-w-[220px] flex-1">
        <Label className="mb-1 block text-[12px] font-semibold text-muted-foreground">
          {t("sret.searchLabel", "بحث برقم المرتجع أو المورد أو الصنف")}
        </Label>
        <Input value={term} onChange={(e) => onTerm(e.target.value)} placeholder="SR-2026-0001…" className="h-9 bg-white" />
      </div>
      {select(t("sret.supplier", "المورد"), supplierId, onSupplier, t("sret.allSuppliers", "كل الموردين"), suppliers.map((s) => [s.id, s.name]))}
      {select(t("sret.settlement", "التسوية"), settlement, onSettlement, t("sret.allSettlements", "كل التسويات"), Object.entries(SETTLEMENT_LABEL))}
      {select(t("sret.decision", "قرار المورد"), status, onStatus, t("sret.allStatuses", "كل الحالات"), Object.entries(RETURN_STATUS_LABEL))}
      {dateField(t("sret.dateFrom", "من تاريخ"), dateFrom, onDateFrom)}
      {dateField(t("sret.dateTo", "إلى تاريخ"), dateTo, onDateTo)}
      <button type="button" onClick={onReset} disabled={!activeCount}
        className="h-9 flex-none rounded-md border border-border bg-white px-3 text-[13px] font-semibold disabled:opacity-45">
        {t("sret.reset", "إعادة تعيين")}{activeCount ? ` (${activeCount})` : ""}
      </button>
    </section>
  );
}
