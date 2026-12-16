import { Search, X } from "lucide-react";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import FilterPanel from "@/cashier/components/ui-kit/FilterPanel";
import { INVENTORY_STATUS } from "@/cashier/lib/format";

const FIELD =
  "h-10 rounded-[10px] border-border bg-[#FBFAF7] px-3 text-[13px] text-foreground transition-[border-color,box-shadow] duration-200 hover:border-primary focus-visible:border-primary focus-visible:ring-0 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
const FIELD_LABEL = "mb-1.5 block text-[11px] font-medium text-muted-foreground";

/** One pick-one filter: "all" is the empty value, so choosing it clears the filter. */
function Pick({ label, allLabel, value, onChange, options }) {
  return (
    <div>
      <Label className={FIELD_LABEL}>{label}</Label>
      <Select value={value || "all"} onValueChange={(v) => onChange(v === "all" ? "" : v)}>
        <SelectTrigger className={FIELD}>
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
 * The stock screen's filters, ordered by how a merchant actually narrows stock:
 * search, stock status, category, branch, size, colour, then brand/season/material.
 * Pure: the page owns the values and the lists, so what is drawn is exactly what is passed in.
 *
 * The branch picker appears only when the shop HAS a second branch: with one warehouse it would be a
 * dropdown whose only answer is the one already shown.
 */
export default function StockFilters({ values, onChange, categories = [], brands = [], seasons = [], materials = [], warehouses = [] }) {
  const { term = "", category = "", brand = "", season = "", material = "", size = "", color = "", status = "", warehouse = "" } = values;
  const set = (key) => (v) => onChange({ ...values, [key]: v });
  const showBranch = warehouses.length > 1;
  return (
    <FilterPanel
      className="animate-inv-rise rounded-[14px] border-border bg-card [animation-delay:.2s]"
      activeCount={[category, brand, season, material, size, color, status, showBranch && warehouse].filter(Boolean).length + (term ? 1 : 0)}
      onReset={() => onChange({ term: "", category: "", brand: "", season: "", material: "", size: "", color: "", status: "", warehouse: "" })}
    >
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="sm:col-span-2 lg:col-span-1">
          <Label className={FIELD_LABEL}>بحث بالمنتج أو اللون أو المقاس أو الكود</Label>
          <div className="relative">
            <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input value={term} onChange={(e) => set("term")(e.target.value)} placeholder="ابحث بالاسم أو اللون أو المقاس أو الكود" className={`ps-10 pe-9 ${FIELD}`} />
            {term && (
              <button type="button" aria-label="مسح البحث" onClick={() => set("term")("")} className="absolute end-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-muted-foreground hover:text-foreground">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
        {/* المقاس واللون نص حر عن قصد: القيم بيكتبها المحل نفسه في الأصناف (M، 42، أحمر…)،
            فقائمة ثابتة في الكود كانت هتفلتر على قيم مش موجودة عند صاحبه. */}
        <Pick label="حالة الرصيد" allLabel="كل الحالات" value={status} onChange={set("status")} options={Object.entries(INVENTORY_STATUS).map(([key, st]) => ({ value: key, label: st.label }))} />
        <Pick label="التصنيف" allLabel="كل التصنيفات" value={category} onChange={set("category")} options={categories.map((c) => ({ value: c.id, label: c.name }))} />
        {showBranch && (
          <Pick
            label="الفرع"
            allLabel="كل الفروع"
            value={warehouse}
            onChange={set("warehouse")}
            options={warehouses.map((w) => ({ value: w.id, label: w.name }))}
          />
        )}
        <div>
          <Label className={FIELD_LABEL}>المقاس</Label>
          <Input value={size} onChange={(e) => set("size")(e.target.value)} placeholder="مثلًا M أو 42…" className={FIELD} />
        </div>
        <div>
          <Label className={FIELD_LABEL}>اللون</Label>
          <Input value={color} onChange={(e) => set("color")(e.target.value)} placeholder="مثلًا أحمر…" className={FIELD} />
        </div>
        <Pick label="العلامة التجارية" allLabel="كل العلامات" value={brand} onChange={set("brand")} options={brands.map((b) => ({ value: b.id, label: b.name }))} />
        <Pick label="الموسم" allLabel="كل المواسم" value={season} onChange={set("season")} options={seasons.map((name) => ({ value: name, label: name }))} />
        <Pick label="الخامة" allLabel="كل الخامات" value={material} onChange={set("material")} options={materials.map((name) => ({ value: name, label: name }))} />
      </div>
    </FilterPanel>
  );
}
