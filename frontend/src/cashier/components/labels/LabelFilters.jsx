import { useEffect, useRef, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { BTN, FIELD, FIELD_HINT, FIELD_LABEL, FIELD_SELECT, FILTER_PANEL, FILTER_PANEL_CONTENT, FILTER_PANEL_HEADER } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtDate } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

// فلاتر شاشة الملصقات: بحث، تصنيف، سحب كميات فاتورة توريد، وتعبئة سريعة.
export default function LabelFilters({ categories = [], orders = [], term, onTerm, category, onCategory, poNumber, onPo, onQuickFill, onReset, filteredCount = 0 }) {
  const t = useOptionalT();
  const activeCount = [category, poNumber].filter(Boolean).length + (term ? 1 : 0);
  // Quick-fill rewrites every filtered variant's count: arm first, confirm
  // second, and disarm after a few seconds (deep-audit D-22).
  const [armed, setArmed] = useState(null);
  const armTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(armTimer.current), []);
  const quickFill = (qty) => {
    if (armed !== qty) {
      setArmed(qty);
      window.clearTimeout(armTimer.current);
      armTimer.current = window.setTimeout(() => setArmed(null), 4000);
      return;
    }
    setArmed(null);
    onQuickFill(qty);
  };

  return (
    <FilterPanel
      className={FILTER_PANEL}
      headerClassName={FILTER_PANEL_HEADER}
      contentClassName={FILTER_PANEL_CONTENT}
      activeCount={activeCount}
      onReset={onReset}
    >
      <div className="grid gap-[3px] sm:grid-cols-[1.2fr_1fr_1.3fr_1.5fr]">
        <div>
          <Label className={FIELD_LABEL}>بحث بالاسم أو الكود أو الباركود</Label>
          <Input
            value={term}
            onChange={(e) => onTerm(e.target.value)}
            placeholder="تيشيرت، كود الصنف، الباركود..."
            className={FIELD}
          />
        </div>

        <div>
          <Label className={FIELD_LABEL}>التصنيف</Label>
          <Select value={category || "all"} onValueChange={onCategory}>
            <SelectTrigger className={FIELD_SELECT}>
              <SelectValue placeholder="كل التصنيفات" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">كل التصنيفات</SelectItem>
              {categories.map((c) => (
                <SelectItem key={c} value={c}>
                  {c}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div>
          <Label className={FIELD_LABEL}>سحب الكميات من فاتورة توريد</Label>
          <Select value={poNumber || "none"} onValueChange={onPo}>
            <SelectTrigger className={FIELD_SELECT}>
              <SelectValue placeholder="اختر فاتورة التوريد" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="none">إدخال يدوي</SelectItem>
              {orders.map((o) => (
                <SelectItem key={o.id} value={o.number}>
                  {o.number} • {o.supplierName} • {fmtDate(o.date)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <span className={FIELD_HINT}>الكميات المسجلة في الفاتورة لكل لون ومقاس</span>
        </div>

        <div>
          <Label className={FIELD_LABEL}>تعبئة سريعة للنتائج المعروضة</Label>
          <div className="flex flex-wrap gap-[3px]">
            <Button className={BTN} onClick={() => quickFill(3)}>
              {armed === 3 ? t("lbl.confirmFill3", { count: filteredCount, _fallback: "تأكيد: ٣ لكل متغير في {count} منتج؟" }) : "٣ لكل متغير"}
            </Button>
            <Button className={BTN} onClick={() => quickFill(5)}>
              {armed === 5 ? t("lbl.confirmFill5", { count: filteredCount, _fallback: "تأكيد: ٥ لكل متغير في {count} منتج؟" }) : "٥ لكل متغير"}
            </Button>
            <Button className={BTN} onClick={() => quickFill(0)}>
              {armed === 0 ? t("lbl.confirmClear", "تأكيد تفريغ الكميات؟") : "تفريغ الكميات"}
            </Button>
          </div>
        </div>
      </div>
    </FilterPanel>
  );
}