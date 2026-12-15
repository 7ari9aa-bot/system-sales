import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { useId } from "react";
import { localize } from "@/cashier/lib/reportText";

import { FIELD_LABEL, FIELD_SELECT } from "@/cashier/components/ui-kit/ledgerStyles";

/** One pick-one filter: "all" is the empty value, so choosing it clears the filter. */
function Pick({ label, allLabel, value, onChange, options }) {
  const id = useId();
  return (
    <div>
      <Label htmlFor={id} className={FIELD_LABEL}>{label}</Label>
      <Select value={value || "all"} onValueChange={(v) => onChange(v === "all" ? "" : v)}>
        <SelectTrigger id={id} className={FIELD_SELECT}>
          <SelectValue placeholder={allLabel} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="all">{allLabel}</SelectItem>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

/**
 * حقول فلاتر الربح ونسبة البيع: العلامة التجارية والموسم والخامة. الحقول بس، من غير لوحة
 * لوحدها: الصفحة بتحطها جنب فلتر الفترة في لوحة فلاتر واحدة، بدل لوحتين فوق بعض كل واحدة
 * بعنوان «فلاتر البحث» وزر «مسح الفلاتر» (مراجعة حية). المكوّن نقي: الصفحة بتملك القيم
 * والقوائم — و"all" بتترجع قيمة فاضية، يعني الفلتر اتشال.
 */
export default function ProfitFilters({ values, onChange, brands = [], seasons = [], materials = [], t = null }) {
  const { brand = "", season = "", material = "" } = values ?? {};
  const set = (key) => (v) => onChange({ ...values, [key]: v });

  return (
    <>
      <Pick
        label={localize(t, "cashier.reports.filter.brand", "العلامة التجارية")}
        allLabel={localize(t, "cashier.reports.filter.allBrands", "كل العلامات")}
        value={brand}
        onChange={set("brand")}
        options={brands.map((b) => ({ value: b.id, label: b.name }))}
      />
      <Pick
        label={localize(t, "cashier.reports.filter.season", "الموسم")}
        allLabel={localize(t, "cashier.reports.filter.allSeasons", "كل المواسم")}
        value={season}
        onChange={set("season")}
        options={seasons.map((name) => ({ value: name, label: name }))}
      />
      <Pick
        label={localize(t, "cashier.reports.filter.material", "الخامة")}
        allLabel={localize(t, "cashier.reports.filter.allMaterials", "كل الخامات")}
        value={material}
        onChange={set("material")}
        options={materials.map((name) => ({ value: name, label: name }))}
      />
    </>
  );
}
