import { Search } from "lucide-react";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { FIELD, FIELD_LABEL, FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// فلاتر سجل المرتجعات: بحث ومدى تاريخ فقط (الخادم لا يسجل العميل أو السبب أو طريقة الاسترداد على المرتجع).
export default function ReturnLogFilters({ term, onTerm, from, onFrom, to, onTo, onReset }) {
  const t = useOptionalT();
  const dateLang = useOptionalLang() === "en" ? "en-GB" : "ar-EG";
  const activeCount = [from, to].filter(Boolean).length + (term ? 1 : 0);
  return (
    <FilterPanel className={FILTER_PANEL} headerClassName={FILTER_PANEL_HEADER} contentClassName={FILTER_PANEL_CONTENT} activeCount={activeCount} onReset={onReset}>
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <Label className={FIELD_LABEL}>{t("cashier.returns.log.searchLabel", "بحث برقم المرتجع أو الفاتورة الأصلية")}</Label>
          <div className="relative">
            <Search className="pointer-events-none absolute start-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input value={term} onChange={(e) => onTerm(e.target.value)} placeholder={t("cashier.returns.log.searchPlaceholder", "POS-RET-… أو POS-…")} className={`${FIELD} ps-6`} aria-label={t("cashier.returns.log.searchAria", "بحث في المرتجعات")} />
          </div>
        </div>
        <div>
          <Label className={FIELD_LABEL}>{t("cashier.returns.log.fromDate", "من تاريخ")}</Label>
          <Input type="date" lang={dateLang} value={from} max={to || undefined} onChange={(e) => onFrom(e.target.value)} className={FIELD} aria-label={t("cashier.returns.log.fromDate", "من تاريخ")} />
        </div>
        <div>
          <Label className={FIELD_LABEL}>{t("cashier.returns.log.toDate", "إلى تاريخ")}</Label>
          <Input type="date" lang={dateLang} value={to} min={from || undefined} onChange={(e) => onTo(e.target.value)} className={FIELD} aria-label={t("cashier.returns.log.toDate", "إلى تاريخ")} />
        </div>
      </div>
    </FilterPanel>
  );
}
