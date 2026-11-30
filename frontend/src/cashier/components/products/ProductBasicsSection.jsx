import { Input } from "@/cashier/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { Textarea } from "@/cashier/components/ui/textarea";
import FormField from "@/cashier/components/products/FormField";
import { DOT, GRID2, INPUT, SECTION, SECTION_HEAD, SECTION_TITLE, SELECT_TRIGGER, TEXTAREA } from "@/cashier/components/products/formStyles";
import NamedPicker from "@/cashier/components/products/NamedPicker";
import { useBrands, useCategories, useCreateBrand, useCreateCategory } from "@/cashier/api/useCatalogWrite";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { resolveSizePreset, sizePresetChoices } from "@/cashier/lib/shopOptions";
import { MATERIAL_MAX_LENGTH } from "@/cashier/lib/material";

// معرّف قائمة اقتراحات الخامة. ثابت لأن الخانة واحدة في الصفحة، والاقتراحات نفسها بتيجي من
// خامات المحل اللي استخدمها فعلاً (زي ما المواسم بتيجي من مواسم المحل).
const MATERIAL_LIST_ID = "product-material-options";


// بيانات الموديل الأساسية: الاسم والفئة والعلامة والموسم والخامة ونظام المقاسات والوصف.
// `materials` هي خامات المحل نفسه (نصوص) اللي بتتعرض كاقتراحات في خانة الخامة؛ الخانة نفسها
// نص حر، فصاحب المتجر يقدر يكتب خامة جديدة من غير ما يختار من القائمة.
export default function ProductBasicsSection({ form, onPatch, sizePreset, onSizePresetChange, materials = [] }) {
  const { options } = useShopOptions();
  const sizeChoices = sizePresetChoices(options.sizeSets);
  const categories = useCategories();
  const brands = useBrands();
  const createCategory = useCreateCategory();
  const createBrand = useCreateBrand();
  return (
    <div className={SECTION}>
      <div className={SECTION_HEAD}>
        <span className={DOT} />
        <h2 className={SECTION_TITLE}>بيانات الموديل</h2>
      </div>

      <div className={GRID2}>
        <FormField label="اسم الموديل">
          <Input value={form.name} onChange={(e) => onPatch({ name: e.target.value })} placeholder="مثال: فستان ورد" className={INPUT} />
        </FormField>

        <FormField label="الفئة">
          <NamedPicker
            items={categories.data ?? []}
            loading={categories.isLoading}
            value={form.categoryId}
            onChange={(id) => onPatch({ categoryId: id })}
            onCreate={(name) => createCategory.mutateAsync(name)}
            noneLabel="بدون فئة"
            addLabel="+ فئة جديدة"
            placeholder="اسم الفئة"
          />
        </FormField>

        <FormField label="العلامة التجارية">
          <NamedPicker
            items={brands.data ?? []}
            loading={brands.isLoading}
            value={form.brandId}
            onChange={(id) => onPatch({ brandId: id })}
            onCreate={(name) => createBrand.mutateAsync(name)}
            noneLabel="بدون علامة"
            addLabel="+ علامة جديدة"
            placeholder="اسم العلامة"
          />
        </FormField>

        <FormField label="الموسم">
          <Input
            value={form.season ?? ""}
            onChange={(e) => onPatch({ season: e.target.value })}
            maxLength={40}
            placeholder="مثال: صيف 26"
            className={INPUT}
          />
        </FormField>

        <FormField label="الخامة">
          <Input
            value={form.material ?? ""}
            onChange={(e) => onPatch({ material: e.target.value })}
            maxLength={MATERIAL_MAX_LENGTH}
            list={MATERIAL_LIST_ID}
            placeholder="مثال: قطن"
            className={INPUT}
          />
          <datalist id={MATERIAL_LIST_ID}>
            {materials.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        </FormField>

        <FormField label="نظام المقاسات">
          <Select value={resolveSizePreset(options.sizeSets, sizePreset)} onValueChange={onSizePresetChange}>
            <SelectTrigger className={SELECT_TRIGGER}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {sizeChoices.map((p) => (
                <SelectItem key={p.key} value={p.key}>
                  {p.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FormField>

        <FormField label="نوع القَصّة (Fit)">
          <Input
            value={form.fit ?? ""}
            onChange={(e) => onPatch({ fit: e.target.value })}
            placeholder="مثال: أوفر سايز (Oversized)، سليم فيت، ريجولار"
            className={INPUT}
          />
        </FormField>

        <FormField label="الفئة المستهدفة">
          <Select value={form.targetGender || "all"} onValueChange={(val) => onPatch({ targetGender: val === "all" ? "" : val })}>
            <SelectTrigger className={SELECT_TRIGGER}>
              <SelectValue placeholder="اختر الفئة المستهدفة" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">للجنسين (Unisex)</SelectItem>
              <SelectItem value="men">رجالي</SelectItem>
              <SelectItem value="women">نسائي</SelectItem>
              <SelectItem value="kids">أطفال</SelectItem>
            </SelectContent>
          </Select>
        </FormField>
      </div>

      <div className={GRID2}>
        <FormField label="دليل المقاس والتلبيس (للذكاء الاصطناعي والعميل)">
          <Input
            value={form.sizeChart ?? ""}
            onChange={(e) => onPatch({ sizeChart: e.target.value })}
            placeholder="مثال: مقاس L يناسب وزن 75-85 كجم وطول 175-180 سم"
            className={INPUT}
          />
        </FormField>

        <FormField label="الوصف والعناية بالقطعة">
          <Input
            value={form.description}
            onChange={(e) => onPatch({ description: e.target.value })}
            placeholder="طريقة الغسيل، تعليمات الكي، ملاحظات الخامة…"
            className={INPUT}
          />
        </FormField>
      </div>
    </div>
  );
}